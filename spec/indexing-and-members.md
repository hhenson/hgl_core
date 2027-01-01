# Indexing and members

Status: IDX-1 through IDX-10 are agreed, with two proposals: the `list.index`
fixed-list read and write rejection code in IDX-6 and IDX-7 (GEN-33), and the
write option's name, kind and values (GEN-26).
`hgl/` exports `getitem_` and `getattr_` and declares the `str` and `bytes`
candidates of `getitem_`. The [accepted](../tests/conformance/language/accepted/element_reads.hgl)
and [runtime](../tests/conformance/runtime/element_reads.hgl) cases cover
these reads (IDX-3, IDX-6). The [accepted](../tests/conformance/language/accepted/date_properties.hgl),
[rejected](../tests/conformance/language/rejected/date_properties.hgl) and
[runtime](../tests/conformance/runtime/date_properties.hgl) cases cover the
date and clock properties (IDX-8).

## Scope and API

The [language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/generics-and-operators.md)
says which index and member reads bind `getitem_` and `getattr_` (GEN-19,
GEN-21), which writes bind `setitem_` and `setattr_` (GEN-20, GEN-21), how
candidates are selected (GEN-5), what ordinary-value reads yield (EXPR-7),
that brackets are a dictionary's strict read and how a result takes its form
from its place (ERR-6, ERR-15), and how temporal reads follow dynamic
selections (TIME-10). This contract defines core's two exported read
identities and their read obligations, what `get` reads of a dictionary
(IDX-4), and core's structural dictionary/list writes, nested missing-entry
and atomic member writes, list-write option (IDX-7), and slices (IDX-10);
[capabilities](capabilities.md) names the operator.

| Syntax | Identity | Contract |
| --- | --- | --- |
| `x[k]` | `getitem_(x, k)` | Element or value at index or key `k` |
| `x.name` | `getattr_(x, "name")` | Member `name` (`const name: str`) of `x` |
| `x[a:b:c]` | `slice(x, a, b, c)` | The elements from `a` up to `b`, every `c`-th of them (EXPR-35, GEN-19f); IDX-10 |
| `x[k] = v` | `setitem_(x, k, v)` | Write at index or key `k` (GEN-20, GEN-21); IDX-7 for structural dictionary/list and atomic writes, and the value/temporal list-write option |
| `x.name = v` | `setattr_(x, "name", v)` | Write member `name` (GEN-20, GEN-21); IDX-7 for nested missing-entry and atomic member writes |

Exported declarations in `hgl/core/core.hgl`:

```hgl
export operator getitem_<C, K, V>(container: C, key: K) -> V
export operator getattr_<S, V>(value: S, const name: str) -> V
```

Value candidates in `hgl/native/indexing.hgl`:

```hgl
native impl const fn getitem_(container: str, key: i64) -> str
native impl const fn getitem_(container: bytes, key: i64) -> i64
```

Exported declarations in `hgl/core/slices.hgl`:

```hgl
export enum ClosedEnds { begin, end, both, neither }
export operator slice<S, R>{closed: ClosedEnds = .begin}(sequence: S, begin: i64? = null, end: i64? = null, step: i64 = 1) -> R
```

## Rules

- **IDX-1.** Read identities and bindings. `x[k]` binds `getitem_(x, k)`, and
  `x.name` binds `getattr_(x, "name")`, where `name` is a `str` constant (the
  language's GEN-19). `getattr_(x, name)` written with a constant `name` is
  the read `x.name` and binds as that read does; of a structural connection's
  field it is the structural projection (GEN-19b). Assignments into a place
  (`x[k] = v`, `x.name = v`) bind neither identity (GEN-20). Nor does a place
  of the language's own types that holds an ordinary value, given to a `var`
  parameter (FN-15; GEN-19c, condition 2). That exception stops there: a place
  that a program's candidate reads is read, as GEN-20 says, and so is a place
  in a connection, as GEN-21 says (GEN-19c, condition 3). Nor is an implied
  member or a qualified name a read (GEN-19c, condition 4).
- **IDX-2.** Reads that take no candidate. In a hook, a child of a type
  with children (`parts[i]`, `quote.bid`, including a `ref` parameter's child) is an
  endpoint and makes no call (ERR-14, TIME-9, FN-16). A property of a
  capability (CAP-1, TIME-8), a native type (NATIVE-6), or a `delta<T>`
  (TYPE-16), and `.value` and `.error` of a `result` (ERR-3) or `capture`
  (ERR-7), are the language's own forms and take no candidate (GEN-19).
- **IDX-3.** Positions. Core's value candidates of `getitem_` take an
  `i64` index `k` (EXPR-7). Of `n` elements, 0 selects the first and an
  index below zero counts from the end (`n + k`).

  | Container | Element |
  | --- | --- |
  | `list<V>` or `list<V, N>` | The `V` at that position |
  | Ordinary tuple | The element at the constant position `k` |
  | `str` | A `str` of one Unicode scalar value |
  | `bytes` | The octet as an `i64` from 0 to 255, wherever a block ends (TYPE-24) |
  | Window | The element of its list, oldest first (TYPE-11) |

  An index at or past `n` or below `-n` is outside the row. A constant
  index outside `list<V, N>` rejects where compiled. An index outside a
  tuple rejects with `tuple.index` (GEN-19d). Other out-of-range reads
  fail at runtime with `value.index_out_of_range`, including constant
  reads of a `str` or a `bytes`. Every index of an empty `str` or `bytes`
  fails. Elements of `str`, `bytes` and windows are read-only (GEN-20,
  GEN-20b).

  In the current hgraph implementation, the `str` candidate walks the
  UTF-8 text from its start to find the character. A negative index can
  require a walk of the whole text.
- **IDX-4.** Dictionaries. Core's value candidate of `getitem_` for
  `dict<K, V>` is a strict point-in-time read (the language's ERR-6): a
  present key returns its `V`, including a held `null` when `V` is nullable,
  and an absent key fails with `value.missing_key`. `get(dictionary, key)`
  is the read that can fail and says so: it gives a `result<V, error>`, a
  success of a present key's value, or for an absent key a failure with
  code `value.missing_key`. Where `V` is nullable, a held `null` is a
  success, so the result tells it from an absent key. The result takes its
  form from its place (ERR-6, ERR-15). `get(dictionary, key, fallback)`
  gives a `V` and no result: a present key's value, or the fallback for an
  absent key. The fallback has exactly the type `V`, one of another type
  rejects (`lookup.default_type`), and it is evaluated even for a present
  key. Only a `null` written as the fallback is no fallback, and that call
  is the two-argument read; any other fallback is a `V`, a null it
  evaluates to where `V` is nullable included. A present zero, false, or
  empty value is not absent.
- **IDX-5.** Structs and errors. Core's value candidate of `getattr_` for a
  struct or an `error` takes a constant field name `name` and returns that
  field's value (GEN-19, EXPR-7). An `error`'s fields are read-only (GEN-20).
- **IDX-6.** Graph reads and program candidates. A program may declare a value
  candidate (`impl const fn`) or a temporal candidate (`impl fn`) of
  `getitem_` for its own types, selected by GEN-5 (GEN-19). Of `getattr_`, it
  may declare an eligible candidate for a type it owns that has no members
  of its own, such as an enum (hgl_spec#708). A read of a struct's field, an
  `error`'s field, a date or clock
  property (IDX-8) or `is_contiguous` of a `bytes` (IDX-9) binds Core's candidate whatever is
  declared, or, of a hook's child, calls none (GEN-19c), and a candidate
  declared outside core naming one of them as its first parameter's type
  rejects where declared (GEN-19, condition 6). The same restriction
  holds through a nullable or a result (GEN-19e). A native type's properties are
  likewise all the members it has: any other name rejects (`member.unknown`)
  whatever is declared, and a candidate of `getattr_` or `setattr_` declared
  outside core naming a native type as its first parameter's type rejects
  where declared (GEN-19c, condition 5). The brackets of a list, a
  dictionary, an ordinary tuple, a `str`, a `bytes` or a window, and the
  written `getitem_(x, k)` call on one, bind core's candidate whatever is
  declared (GEN-19d, condition 1): of an ordinary value, of a structural
  connection and of an atomic one, each as
  GEN-19a has it. Of a hook's child they call none (GEN-19c). A candidate of
  `getitem_` declared outside core that writes one of those types as its
  first parameter's type rejects where declared (GEN-19d). In
  composition, a structural projection selects the child connection through
  the temporal candidate, or lifts the value candidate (FN-6) where the type
  declares no temporal one; an atomic projection lifts the value candidate
  (GEN-19, GEN-21). A `str`, a `bytes` and a window have no child. An
  element read lifts the value candidate, using the list's candidate for
  a window (TYPE-11). Each admitted tick of the container or index gives
  a tick, even for an equal element. An out-of-range read fails the node
  in that cycle. A lifted value candidate follows FN-11 and FN-12: an
  input with a declared default or a nullable parameter contract binds its
  default or `null` when invalid on an admitted notification, every other
  input must satisfy ordinary `valid`, silent valid inputs retain their
  values, and a struct, tuple, fixed-size list, or window read whole
  requires `all_valid` (an incomplete one binds no fallback and invokes no
  call), while an unsized list or dictionary requires ordinary `valid`; a
  child at any depth that is a struct, tuple, fixed-size list or window,
  valid and not all valid, also holds the call back (LIFT-11). Core's
  structural candidates select a child connection without creating a node
  for a constant struct field, tuple index, in-bounds `list<V, N>` index,
  or non-negative constant `list<V>` index (EXPR-7, GEN-19, GEN-21). Core's
  temporal candidate for a `dict<K, V>`, growing `list<V>` or fixed
  `list<V, N>` with a connection key or index follows the child it
  selects (the language's TIME-10). If the key or index ticks and
  still selects the same child, the reader ticks only if the child
  does. The collection can change the selection on its own. For example,
  `xs[-1]` follows the new last position when a growing list shrinks
  to a shorter nonempty list. See END-9 for a window in the selection.
  Where the key or index is invalid, the read is invalid and does not
  fail. A key a dictionary has not, or an index a growing list has not, constant or a
  connection, makes the read not valid until that child exists, and is then
  that child's; on a growing list, an out-of-range index of either kind does
  not fail.
  A temporal list index below zero, constant or a connection, counts from the
  end of the list as it then is (EXPR-7, GEN-21): a constant one of a growing
  list is followed as a connection is. On `list<V, N>` a connection index
  outside bounds fails the reading node with `value.index_out_of_range`
  (ERR-7), and a constant index outside `list<V, N>` or
  `atomic<list<V, N>>` rejects where compiled (GEN-21). Proposed: the
  rejection's code, `list.index` (GEN-33). A lifted value candidate fails its
  node in a cycle where the value read fails (GEN-21).
- **IDX-7.** Structural dictionary/list writes, nested and atomic member
  writes, and the list-write option. IDX-6 gives the
  corresponding reads: a structural read follows the selected child, while a
  lifted atomic read computes from the whole payload. GEN-5 selects a write
  candidate. GEN-20 and GEN-21 own the graph-place contract and rebinding
  order: each key is evaluated once, nested levels are read once and written
  back innermost first, and a temporal candidate rebinds the place rather than
  changing storage (EXPR-15, EXPR-18, FN-15). This rule gives the Core
  candidate behavior within that contract. Failure propagation is ERR-7's.
  Where a level read is a structural entry of a dictionary,
  `next[k].qty = price` for a `dict<str, Level>`, a key the dictionary has
  not is added: its read is not valid, and the write back adds the
  entry, which holds what was written, a `Level` with that field alone.
  In a graph this stands in place of the failure FN-15 gives such a key
  in value code. An entry of a `dict<str, atomic<Level>>` is added where
  it is assigned whole, `next[k] = level`, or where the atomic write
  (below) gives a payload. `next[k].qty = price` there, for a key the
  dictionary has not, adds the entry where a `Level` can be constructed
  from `qty` alone, while `price` is valid. Where it cannot, the temporary is not valid, the
  write back of a value that is not valid adds no entry, and nothing
  fails. So it is with a `list<atomic<Level>>` that grows:
  `next[i].qty = price` at a position the list has not, or one that
  holds no value, extends the list where a `Level` can be so
  constructed, and otherwise extends none, writes nothing and fails
  nothing.
  An atomic connection has no child to rebind, so an assignment into
  one, `quote.bid = price` for `quote: atomic<Quote>`, computes from the
  whole payload as its read does (EXPR-7): core's candidate rebinds it
  to the output of a node. That output is what the original and the
  value hold in the cycle: the node gives it when either ticks or
  ceases to be valid, and holds nothing over from an earlier cycle.
  While the value is not valid the output is not valid: there is no
  part to write. While the value is valid and the original holds a
  payload, the output is the original's payload with that part from
  the value: a copy of it with that part changed. While the original
  is not valid, or holds null, there is no payload to copy. Where the
  type can be constructed from that part alone, which
  the compiler sees from the type, a struct that is not abstract
  (TYPE-3) whose every other field has
  a default or is optional (TYPE-4, TYPE-5), the output is then the
  payload so constructed, from the cycle the original ceases to hold
  one as from a tick of the value. Where it cannot, the output is then
  not valid. The candidate takes an `atomic<S?>` as it does an
  `atomic<S>` (TYPE-14): its null is no payload, so the write copies or
  constructs an S and gives no null, and where no S can be constructed
  an original that holds null leaves the output not valid, as one that
  is not valid does. An index, a key or a position written into an
  atomic connection, `xs[i] = v`, is the same write, where the payload
  is a list, sized or not, a dictionary, or a tuple, at a constant
  position (EXPR-7), and where it is one of those written with `?`,
  whose null is no payload: the copy has that element
  changed as EXPR-3 changes the ordinary value, a key the
  dictionary has not added. A collection or a tuple is constructed from
  no one element, so such a write gives a payload only while the
  original holds one. A key or an index that is a connection is a third
  input of the node, which gives its output when that ticks or ceases to
  be valid as well. While it is not valid nothing is written,
  whatever the value holds: the output is what the original is, its
  payload, its null, or not valid, as a structural write leaves its
  place (below). While it is valid the output is as above: not valid
  while the value is not valid or the original holds no payload. The
  index is evaluated against the payload only where there is a write to
  make, the original holding a payload and the index and the value
  valid, so nothing fails otherwise. An ordinary list has no position
  that holds no value, so an
  index outside the payload, at or past its size or below the negative
  of it, extends nothing: it fails the node in that cycle with
  `value.index_out_of_range`, or under the option GEN-20 gives leaves
  the output what the original holds. A constant index outside an
  `atomic<list<V, N>>` does not run: it rejects where it is compiled,
  whatever option the call gives (EXPR-7), as its read does, and a
  position outside a tuple rejects as its read does (`tuple.index`).
  What follows is the contract of core's candidates for a structural
  dictionary and a structural list; a candidate a program declares leaves its `var` what its
  body does. With a key that is a connection, the place is rebound to the original
  with the entry of the current key taken from the value. When the key
  ticks, the entry of the key it left is again what the original has
  there, and is removed where the original has none. While the key is
  not valid nothing is written: the place holds what the original
  does. A list's index, a constant or a connection, counts from the end
  of the list as it then is where it is below zero. A list that grows
  is extended by a write at or past its size while the value is valid:
  it has that position
  from the value, and the positions between hold none and are not valid
  until written, as a delta that writes past the end leaves them
  (TYPE-16). One that has published none, or was last made not valid
  whole, is extended as an empty one is. While the value is not valid
  such a write adds no position, and the list has the size the original
  has. So the list's size is the original's, or one past the current
  index where that is more and the index and the value are valid: when
  the index ticks, or it or the value is no longer valid, the positions
  an earlier write had added past that size are removed, and are not
  kept as positions that hold no value. This is a connection's: an ordinary list is grown by no
  assignment (EXPR-3). A list is of the type that the expression or place
  indexed has, `xs` in `xs[i]` and in `xs[i] = v`, in that function and
  that instance (GEN-7): a
  `list<V>` parameter given a connection of a `list<V, N>`
  (TYPE-10) is a list that grows in that function. A write at or past
  its end there extends it and a read outside it is not valid, as of
  any `list<V>`; the fixed list the function was given is as it was.
  Of a structural list, only where that type is a `list<V, N>` does an
  index at or past the size fail, a read outside the list fail, or a constant index outside
  it reject. An index before the first position, below the
  negative of the size, fails the write in that cycle with
  `value.index_out_of_range`, and so does any index outside a
  `list<V, N>`, a constant one of which rejects where it is compiled,
  as its read does. The failure is as one raised in a `when` is, which
  fails its node in that cycle, within whatever
  `capture` bounds the graph the write stands in (ERR-7). Under
  the option GEN-20 gives, the write does not fail there, and the place
  holds what the original does.
  A place in a structural connection of a `T?`, T a struct, a list, a
  dictionary or a tuple, is written by the same candidates as one in a
  connection of the T, and stays a connection of the `T?` (GEN-21c,
  condition 7). A null that the original holds is no payload: nothing is
  read, and no cycle fails with `value.null`. The place is what the
  original and the value hold in the cycle, and holds nothing over from
  an earlier one. While the original holds a null, a valid value leaves
  the child written alone valid, and the place holds no null; while the
  value is not valid, the place holds the null. A list or a dictionary
  that holds a null is written as one that has published none: a list
  that grows is extended as an empty one is, and an index below zero
  fails as on an empty one. While a key or an index is not valid nothing
  is written, and the place holds what the original does, its null too.
  An index outside a `list<V, N>?` fails as one outside a `list<V, N>`
  does.
  Core's candidates of `setitem_` for a list, the value one and the
  temporal ones, for a structural list and for an atomic one (GEN-21),
  each declare an option (GEN-6) under which an index that would fail the
  write writes nothing instead. Proposed: of the option that core's candidates
  of `setitem_` for a list declare (GEN-20c, condition 1), its name, `outside`,
  its kind (GEN-6), and its values, `.fail`, the default, and `.skip`, which
  core's declaration settles (GEN-26). A constant index outside a fixed-size
  list still rejects where it is compiled. Proposed: the fixed-list write
  rejection has code `list.index`, as the read does (IDX-6, GEN-33).
- **IDX-8.** Date and clock properties. For each property of a type
  in the language's TYPE-2 table, Core supplies a value candidate of
  `getattr_` taking the value and the constant name. It gives an `i64`.
  Read a `datetime` in UTC and a `zoned_datetime` in its zone at the
  instant in question. For a `date`, `time`, `civil_datetime` or
  `zoned_time`, read the parts the value holds. No calendar or zone
  conversion is needed for a `zoned_time`.

  | Property | Value |
  | --- | --- |
  | `year` | The Gregorian year |
  | `month` | January is 1 and December is 12 |
  | `day` | Day of the month, from 1 |
  | `hour` | Hour of the day, 0 to 23 |
  | `minute`, `second` | Minute of the hour or second of the minute, 0 to 59 |
  | `microsecond` | Microseconds since the start of the second, 0 to 999999 |

  The properties are read-only. No candidate of `setattr_` writes
  one (GEN-20). The read of a connection lifts the value candidate
  (IDX-6). It ticks with the input, including when the part stays
  the same. For example, 28 and 29 February 2024 give two ticks of 2
  for `month`.
- **IDX-9.** Core supplies a value candidate of `getattr_` for a `bytes` and
  the name `is_contiguous`. It gives the `bool` that the language's TYPE-24
  describes. It is read-only: no candidate of `setattr_` writes it (GEN-20).
  The read of a connection lifts the candidate (IDX-6), and ticks with the
  input.
- **IDX-10.** Slices. Core supplies value candidates of `slice` for a `str`,
  a `bytes` and a `list<T>`. Each gives the elements that the language's
  EXPR-35 takes, as a value of the row's kind. A position counts Unicode
  scalar values, octets or entries. Any `i64` is an end, and any but 0 a
  step. The compiler gives a tuple's slice its type (GEN-19f).

  A step of 0 in a slice that is core's (GEN-19f, condition 1), in brackets
  or by name:

  | The step of 0 is | Then |
  | --- | --- |
  | A compile-time constant (GEN-8c), as in `slice("abc", step: 0)` | The call rejects with `slice.step` (EXPR-35, condition 4) |
  | Any other | The slice fails with `numeric.out_of_range`, of an empty row too |

  GEN-21h, condition 6, says when a slice of a connection fails so. For any
  other type its candidate says what a step of 0 is (GEN-19f, condition 3).

  The candidate for a list gives a `list<T>`, with no size, of a
  `list<T, N>` too. The language gives the slice of a `list<T, N>` a size,
  or makes no call, in these cases:

  | The `list<T, N>` | Its ends, `step` and `closed` | The slice |
  | --- | --- | --- |
  | An ordinary value, where a `list<T, M>` is expected | Compile-time constants that take M entries | That `list<T, M>` (EXPR-35, condition 5): `let pair: list<i64, 2> = slice(xs, end: 2)` |
  | A connection | Compile-time constants | The M children taken, a `list<T, M>`, whether or not its place expects one. No node. It ticks when one of those children does (GEN-21h, condition 1) |
  | A connection | Ordinary values fixed when the graph is built, not all of them such constants | The children taken, a `list<T>`. It ticks when one of those children does (GEN-21h, condition 1) |

  A slice of the last two rows that takes no child publishes once, when the
  graph starts (GEN-21h, condition 7).

  The option `closed` says which of the elements at `begin` and at `end` are
  taken, where the walk comes to them. It leaves out the element at the
  position written, not the nearest one: `slice{closed: .end}(xs, 10, null, -2)`
  of six elements takes 5, 3 and 1.

  | `closed` | At `begin` | At `end` |
  | --- | --- | --- |
  | `.begin`, the default | Taken | Left out |
  | `.end` | Left out | Taken |
  | `.both` | Taken | Taken |
  | `.neither` | Left out | Left out |

  Each row has three candidates, so that a lifted call by name waits (FN-11)
  for a `begin` that is an `i64`, and for an `i64` `end` beside one. An `end`
  alone and a `step` are not waited for: until they have a value the slice
  goes to the row's end, or has a step of 1. An end of type `i64?` with no
  value is a null. What brackets wait for is GEN-21h's.

  The row is supplied as FN-11 says: a `str`, a `bytes` or a `list<T>` where
  it is valid, and a `list<T, N>` or a window where it is all valid. A struct,
  a tuple, a fixed-size list or a window inside the row that is valid and not
  all valid holds the call back too. Each admitted call publishes its result (FN-6): an equal `str` or `bytes` is a
  tick, and an empty list after an empty list is none (GEN-21h, condition 8).

  | Candidate's ends | The call |
  | --- | --- |
  | `begin: i64? = null, end: i64? = null` | `slice(xs)`, `slice(xs, end: n)`, `slice(xs, step: n)` |
  | `begin: i64, end: i64? = null` | `slice(xs, n)` |
  | `begin: i64, end: i64` | `slice(xs, m, n)` |

  Implementation note, and no rule: on the hgraph target a slice of a `bytes`
  with a step of 1 shares the row's blocks. A piece at either end of it that
  is at most an eighth of its block is copied, so that a short slice keeps no
  large block. No program may rely on where a block ends (TYPE-24).

## Examples

Accepted expressions for date and clock properties (IDX-8). The two September values denote the same instant.

| Expression | Result |
| --- | --- |
| `(@2024-02-29).day` | 29 |
| `getattr_(@09:30:05.012, "microsecond")` | 12000 |
| `(@2026-09-03T00:30+01:00).day` | 2 |
| `(@2026-09-03T00:30+01:00[Europe/London]).day` | 3 |

Accepted illustration; built-in `getitem_` / `getattr_` candidates and
bracket/dot dispatch conformance remain planned:

```hgl
struct FlagBox {
    flag: bool
}

enum Side { buy, sell }

impl const fn getitem_(container: FlagBox, key: bool) -> bool => key
impl const fn getattr_(value: Side, const name: str) -> bool => convert<str>(value) == name

test explicit_reads {
    let box = FlagBox(flag: true)
    let side = Side.buy
    assert getitem_(box, true)
    assert getattr_(side, "buy")
    assert side.buy
    assert box.flag
}
```

Accepted fragments, the fallback of `get` (IDX-4), with `book` a
`dict<str, i64>`, `notes` a `dict<str, i64?>`, and `other` an `i64?`:

```hgl
let a: i64 = get(book, key, 0)
let b = get(book, key, null)
let c = get(notes, key, other)
```

`a` is the book's value for the key, or 0 for a key it has not: the
fallback gives an `i64`, and nothing fails. In `b` the `null` is written,
so it is no fallback and the call is the two-argument read: `b` holds a
`result<i64, error>`, as `get(book, key)` gives. In `c` the fallback is an
expression of exactly the dictionary's value type, `i64?`, so `c` is an
`i64?` and no result: for a key `notes` has not it is what `other`
evaluates to, a null included. Deliberate rejection: `get(book, key,
"none")`, a fallback that is not exactly `V` (`lookup.default_type`).
Core's [dictionary read cases](../tests/core_conformance/dictionary_get.hgl)
and the [rejections](../tests/conformance/language/rejected/dictionary_get.hgl)
observe the rule.

Accepted illustration, bounded fragment (IDX-7); the option's name, kind and
values are proposed (GEN-26). The `setitem_` call is positional and writes no
candidate parameter names from GEN-27. Conformance is planned under WRITE-11;
no execution is claimed:

```hgl
struct Quote {
    bid: f64
    ask: f64
}

struct Level { qty: f64 }

fn nested(levels: dict<str, Level>, symbol: str, qty: f64) -> dict<str, Level> {
    var next = levels
    next[symbol].qty = qty
    return next
}

fn rebid(quote: atomic<Quote>, price: f64) -> atomic<Quote> {
    var next = quote
    next.bid = price
    return next
}

fn marked(book: dict<str, f64>, symbol: str, price: f64) -> dict<str, f64> {
    var next = book
    next[symbol] = price
    return next
}

fn placed(row: list<f64>, at: i64, price: f64) -> list<f64> {
    var next = row
    setitem_{outside: .skip}(next, at, price)
    return next
}
```

For `book` holding `{"a": 1.0}`, `symbol` ticking `"a"` then `"b"` and
`price` holding `9.0`, `marked` gives `{"a": 9.0}` and then
`{"a": 1.0, "b": 9.0}`: moving the key restores the original entry at `"a"`.
For `row` holding `[1.0, 2.0]`, `price` holding `9.0` and `at` ticking 5 and
then 3, `placed` gives six positions and then four: the fifth and sixth are
removed. The first result has `1.0` and `2.0` in its first two positions,
three positions that are not valid, and `9.0` in its sixth. The second has
`1.0` and `2.0`, one position that is not valid, and `9.0` in its fourth.
Each gap holds no value, not a published null: `valid` of that child is false,
while a whole `list<f64>` read gives NaN there (TIME-1, END-8), as the
[existing executable gap case](../tests/conformance/runtime/collection_ticks.hgl)
observes. Until `price` is valid, `placed` gives `[1.0, 2.0]`. Given a
`list<f64, 2>` for `row`, it gives the same results: the parameter is a
`list<f64>` in `placed`.

For `levels` holding `{"a": Level(qty: 1.0)}` and `symbol` ticking `"b"`,
`nested` adds `"b": Level(qty: 9.0)` while `qty` holds 9.0, and adds no entry
while `qty` is not valid. This is a nested write through a missing structural
entry, not a child-following read or an atomic whole-payload write.

`rebid` gives nothing until `quote` and `price` are valid: a `Quote` is not
constructed from `bid` alone. With `ask: f64?` in its place it gives
`Quote(bid: price)` from the cycle `price` ticks, and again from the cycle a
`quote` that held a payload ceases to be valid. This atomic write copies an
existing payload or constructs a whole one; it does not follow a child.

Deliberate source rejection: a constant index outside a fixed-size list,
structural or atomic, rejects where compiled whatever option the call gives
(IDX-7). Proposed: `list.index` is the code of this fixed-list write
rejection, as of the corresponding read (IDX-6, GEN-21).
