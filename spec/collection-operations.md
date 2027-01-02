# Collection operations

Status: COLL-1 through COLL-11 are agreed, but for the sentences of COLL-8
and COLL-9 that begin "Proposed:". The declarations are reference
declarations: `hgl/` declares `len`, `has` (with the store's candidate of
[capabilities](capabilities.md) CAP-6, and the dictionary and set
candidates shown), `remove` (its operator without `var` until
hgl-compiler#1052 and hgl_core#187; each candidate marks `var`),
`in_`, `make_set_` and `make_dict_` with the candidates shown, and `add_`
for lists, sets and dictionaries and `sub_` for sets and dictionaries.
`difference`, which an example here calls, is declared too (SET-3).

## Scope and API

The [language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/types-and-values.md)
says what a list, a set and a dictionary are and how each is written out
and read. This contract has the operations value code asks of a
collection it holds: how many entries it has, whether it has a key, a
member or a dictionary entry, the same collection without one, and what
`+` and `-` give for two of them. It
has the two operators a set and a dictionary written out with
connections are the calls of (the language's EXPR-33).
[List operations](list-operations.md) give a list more entries, and
[mapping and reduction](mapping.md) has the operations on two sets, the
members one has and the other has not among them (SET-3).

| Core API | Contract |
| --- | --- |
| `len(values)` | The number of entries of a list, a set, a dictionary, a `str` or a `bytes` |
| `has(store, key)` | Whether a dictionary has the key, or a set the member |
| `entry in values` | Whether a list or set has the entry, or a dictionary has the key or key-value entry |
| `remove(var values, key)` | The dictionary without the key, or the set without the member |
| `a + b` | Two lists joined, or the union of two sets or two dictionaries; also a list or a set with one entry more |
| `a - b` | The members, or the entries by key, that `a` has and `b` has not |
| `make_set_(members...)` | The set of its arguments; `{bid, ask}` with a connection |
| `make_dict_(entries...)` | The dictionary of its key-value pairs |

Reference declarations:

```hgl
export operator len<C>(values: C) -> i64
native impl const fn len<T>(values: list<T>) -> i64    # a list<T, N> too
native impl const fn len<T>(values: set<T>) -> i64
native impl const fn len<K, V>(values: dict<K, V>) -> i64
native impl const fn len(values: str) -> i64
native impl const fn len(values: bytes) -> i64

# Core's, with the store's candidate (CAP-6):
#     export operator has<S, K>(store: S, key: K) -> bool
native impl const fn has<K, V>(store: dict<K, V>, key: K) -> bool
native impl const fn has<T>(store: set<T>, key: T) -> bool

export operator in_<T, C>(entry: T, values: C) -> bool
impl const fn in_<T>(entry: T, values: list<T>) -> bool    # a list<T, N> too
    requires eq_(T, T) -> bool
impl const fn in_<T>(entry: T, values: list<T?>) -> bool   # a list<T?, N> too
    requires !nullable_operand(T) -> T && eq_(T?, T?) -> bool
impl const fn in_<T>(entry: T, values: set<T>) -> bool
impl const fn in_<K, V>(entry: K, values: dict<K, V>) -> bool
impl const fn in_<K, V>(entry: tuple<K, V>, values: dict<K, V>) -> bool
    requires eq_(V, V) -> bool

export operator remove<C, K>(var values: C, key: K)
native impl const fn remove<K, V>(var values: dict<K, V>, key: K)
native impl const fn remove<T>(var values: set<T>, key: T)

export operator make_set_<T>(members: ...T) -> set<T>
impl const fn make_set_<T>(members: ...T) -> set<T>

export operator make_dict_<K, V>(entries: ...tuple<K, V>) -> dict<K, V>
impl const fn make_dict_<K, V>(entries: ...tuple<K, V>) -> dict<K, V>

# COLL-8, two lists, and one with an entry more. The first is the more
# specific at `rhs` and the second at `lhs`, so neither outranks the other
# (the language's GEN-12a).
impl const fn add_<C, T>(lhs: C, rhs: list<T>) -> list<T> requires C == list<T>
impl const fn add_<T>(lhs: list<T>, rhs: T) -> list<T>

# COLL-8, two sets, and one with a member more. The left operand binds T, so
# `marks + {,}` is read as its type. The third is the second for a member that
# is a set: it is more specific than the first at `lhs`, and the first than it
# at `rhs`, so `groups + {,}` is ambiguous.
impl const fn add_<T>(lhs: set<T>, rhs: set<T>) -> set<T>
impl const fn add_<T>(lhs: set<T>, rhs: T) -> set<T>
impl const fn add_<T, E>(lhs: set<set<T>>, rhs: E) -> set<set<T>> requires E == set<T>

# COLL-8: `prices + [2]` for a `list<f64>`. The left operand binds T, so the
# literal is read as its type. An entry that is a list has no such candidate.
impl const fn add_<T>(lhs: list<T>, rhs: list<T>) -> list<T>
    requires !list_entry(T) -> bool

# COLL-8, a list of a fixed size on the left. Proposed. A sum asked to grow
# takes the third. The fourth is the entry's candidate for an entry that is a
# list: it is more specific than the first at `lhs`, and the first than it at
# `rhs`, so `f + []` is ambiguous. The fifth is to the third as the fourth is
# to the first, for a sum asked to grow.
impl const fn add_<T, N, M>(lhs: list<T, N>, rhs: list<T, M>) -> list<T, N + M>
impl const fn add_<T, N>(lhs: list<T, N>, rhs: T) -> list<T, N + 1>
impl const fn add_<T, N>(lhs: list<T, N>, rhs: list<T>) -> list<T>
impl const fn add_<T, N>(lhs: list<list<T>, N>, rhs: list<T>) -> list<list<T>, N + 1>
impl const fn add_<T, N, E>(lhs: list<list<T>, N>, rhs: E) -> list<list<T>>
    requires E == list<T>

# COLL-8, a row of fixed size zero. Proposed. The outer size N prefers
# the fixed result for a typed row. Both leave a join more specific at rhs.
impl const fn add_<T, N, E>(lhs: list<list<T, 0>, N>, rhs: E) -> list<list<T, 0>, N + 1>
    requires E == list<T, 0>
impl const fn add_<T, E>(lhs: list<list<T, 0>>, rhs: E) -> list<list<T, 0>>
    requires E == list<T, 0>

impl const fn add_<K, V>(lhs: dict<K, V>, rhs: dict<K, V>) -> dict<K, V>

# COLL-9. Those of a set are declared as COLL-8's are. Proposed: the second
# and the third.
impl const fn sub_<T>(lhs: set<T>, rhs: set<T>) -> set<T>
impl const fn sub_<T>(lhs: set<T>, rhs: T) -> set<T>
impl const fn sub_<T, E>(lhs: set<set<T>>, rhs: E) -> set<set<T>> requires E == set<T>
impl const fn sub_<K, V>(lhs: dict<K, V>, rhs: dict<K, V>) -> dict<K, V>
```

`list_entry` is a private operator of core, with a candidate for a list
alone. `nullable_operand` is another, with a candidate for a `T?` that gives a
`T?`. It takes a plain `T` too, widened, so it is the requirement with its
result, `nullable_operand(T) -> T`, that holds only for a T that takes null. The
bodies of `add_` and `sub_` call private functions of core or native functions
for their collection operations (CORE-11). The candidates of `in_` that compare with `==`
require `eq_`, and so follow a `compare_` that a program declares (OPS-12;
CORE-11, way 4). A key and a member are found with a private native
function even where a program supplies `has` or `get` for a collection
with a type it declares.

Each candidate takes its operator's parameter names (the language's
GEN-6), so a dictionary and a set are `has`'s `store`. `len`, `has`,
`in_`, `remove`, `make_set_` and `make_dict_` are prelude names: outside
core a module declares none of them (the language's UNIT-12). Core's
candidates of `in_`, `make_set_` and `make_dict_` are written in HGL; that of
`make_set_` reads its members with a private native function
(CORE-11).

## Rules

- **COLL-1.** `len(values)` is the number of entries `values` holds, an
  `i64`: the entries of a list, which for a list of a fixed size is that
  size (the language's TYPE-10); the members of a set; the keys of a
  dictionary; the characters of a `str`, as [formatting](formatting.md)
  counts them for a width (FMT-4); and the bytes of a `bytes`. Of one that
  holds nothing it is 0.
- **COLL-2.** `has(dictionary, key)` is whether the dictionary has `key`:
  true exactly where `get(dictionary, key)` is a success (the language's
  ERR-6). A key that holds null, in a dictionary whose values are
  nullable, is one it has, as a key of the store is (CAP-6).
- **COLL-3.** `has(members, key)` is whether the set `members` has `key`
  as a member. A list has no candidate: `has` does not search one.
- **COLL-4.** `remove(values, key)` gives the place `values` the
  dictionary it held without the entry of `key`, or the set it held
  without the member `key`. A key or a member the collection has not
  leaves it as it was, and is no failure. It returns nothing. It takes its
  collection as a `var` parameter, as `append` does, and what LIST-3 says
  of that call holds of this one: the call assigns the place, and a value
  taken from the place before the call is as it was.
- **COLL-5.** `len`, `has`, `in_` and `remove` have value candidates
  alone. In a graph `len`, `has` and `in_` given a connection are lifted
  (the language's FN-6): a tick of any argument activates the call, the
  language says whether it is then evaluated (FN-11, FN-12), and each
  evaluation it admits publishes its answer, one equal to the last
  included. So `has(limits, name)` publishes nothing while its key is not
  valid, whatever the dictionary holds. For a list whose entries take null,
  `in_(entry, values)` does not wait for `entry`, an `i64?` for a
  `list<i64?>`: it is a null while it is not valid (LIFT-5). It waits for an
  `i64` looked for there, which is never a null (COLL-6). `remove` marks a
  `var`, so it is not lifted and is no candidate for a connection (FN-15): a
  call that gives it one rejects (`connection.as_constant`). A key leaves a
  temporal dictionary, and a member a temporal set, by its delta (TYPE-16).
- **COLL-6.** `entry in values` calls `in_(entry, values)` (the language's
  EXPR-21). For a list it is true exactly where one of the list's entries
  compares equal to `entry` by `==`; for a set, exactly where `entry` is a
  member. A list whose entries take null is also asked for a value that
  takes none, an `i64` in a `list<i64?>`. It is never looked for as a null,
  and is compared with each entry by the `==` of two `i64?`, for which a null
  and a number differ. A `compare_` that a program declares for its own `T?`
  decides that `==` too (OPS-12). For a
  dictionary the key candidate is true exactly where the dictionary has
  `entry` as a key, whatever value it holds. The dictionary-entry
  candidate takes `entry: tuple<K, V>` and is true exactly where the
  dictionary has the tuple's first item as a key and that key's value
  compares equal to its second item by `==`. Ordinary candidate selection
  (GEN-5) distinguishes the two dictionary forms: with
  `d: dict<str, i64>`, `("a", 1) in d` tests the entry, while with
  `d2: dict<tuple<str, i64>, bool>`, `("a", 1) in d2` tests that tuple as
  a key alone.
- **COLL-7.** `make_set_(members...)` is the set of its arguments: two
  arguments of one value are one member (COLL-11), and none gives the empty
  set. `make_dict_(entries...)` is the dictionary of its arguments, each a
  `tuple<K, V>` of a key and its value: of two pairs with one key, the
  value written last is held, and none gives the empty dictionary. A set
  written out with an entry that is a connection, `{bid, ask}`, is
  `make_set_(bid, ask)`. A lifted dictionary literal with `name` as its
  key and `bid` as its value is `make_dict_((name, bid))` (EXPR-33).
  Each has a value candidate alone. Given a
  connection in a graph it is lifted (FN-6), as COLL-5 says of `len`,
  `has` and `in_`: each evaluation admitted (FN-11) writes the
  collection whole. An argument that is a struct, a tuple, a fixed list
  or a window is supplied only where it is all valid (FN-11), so a pair
  given by name as one `tuple<K, V>` connection, `make_dict_(entry)`,
  holds the call back while it is valid and not all valid. The pair of a
  lifted dictionary literal is supplied where `name` and `bid` would
  each be as arguments of their own (EXPR-33). A set is published as
  its change from the set the node holds (TIME-7), so an evaluation
  that gives the set already held is no tick. Called by name, neither
  rejects a repeated constant: `make_set_(1, 2, 1)` is `{1, 2}`, and
  `make_dict_(("a", 2.0), ("a", 1.0))` holds 1.0 under `"a"`. That
  check is the literal's (EXPR-9, EXPR-33).
- **COLL-8.** `a + b` joins two collections of one type and gives a new one.
  Two lists give the entries of `a` and then those of `b`, in order. Two sets
  give the members either has, as `union` does (SET-2). Two dictionaries give
  the keys either has, and a key that both have holds `b`'s value. A list and
  an entry, `xs + 3`, give the list with that entry last. A set and a member,
  `marks + 2`, give the set with that member, and one it has already changes
  nothing. The collection is the left operand: `3 + xs` has no candidate
  (`operator.no_candidate`). Neither has a dictionary with one key-value pair.
  Where the right operand fits both as a collection and as an entry, and
  nothing ranks one first, the call is ambiguous (`operator.ambiguous`), as
  ASG-4 says of `+=`: `rows + []` for a `list<list<i64>>`, and `groups + {,}`
  for a `set<set<i64>>`. Brackets are always a list (the language's EXPR-9).
  So `s + []` for a `set<list<i64>>` adds an empty list as a member, and
  `marks + [2]` for a `set<i64>` and `groups + []` have no candidate
  (`operator.no_candidate`). Proposed: a literal on the right is read as the
  left's type, `prices + [2]` for a `list<f64>`. Where the left operand is a
  list that grows and its entries are themselves lists, the literal is read as
  the type asked of the sum, and with none asked it has the type it has alone:
  for a `list<list<f64>>`, `let more = grid + [[2]]` rejects
  (`operator.no_candidate`) and `grid + [[2.0]]` does not. Proposed: a
  `list<T, N>` and a `list<T, M>` give a `list<T, N + M>`, a `list<T, N>` and
  an entry a `list<T, N + 1>`, and a list of a fixed size with one that grows
  a `list<T>`, as does any sum of lists where a `list<T>` is asked for.
  Proposed: for an `f: list<list<i64>, 2>` or `f: list<list<i64, 0>, 2>`,
  `f + []` is ambiguous (`operator.ambiguous`), as `rows + []` is, with no
  type asked of the sum and with a growing list of the same rows. A size
  asked for settles it: 2 joins the two, and 3 adds the entry. For a list
  whose entries are `list<i64>?`, `[]` is the
  list to join: as an entry it would be widened (the language's GEN-5l).
- **COLL-9.** `a - b` of two sets of one type has the members `a` has and `b`
  has not, as `difference` does (SET-3). Of two dictionaries of one type it
  has the entries of `a` whose key `b` has not, whatever value `b` holds for a
  key. Two lists have no `-` (`operator.no_candidate`): [`map`](mapping.md)
  applies `sub_` to their entries. Proposed: a set less a member, `marks - 2`,
  is the set without it, and a member the set has not leaves it as it was.
  Proposed: `groups - {,}` for a `set<set<i64>>` is ambiguous
  (`operator.ambiguous`), as `groups + {,}` is.
- **COLL-10.** The candidates of COLL-8 and COLL-9 are value candidates alone.
  In a graph a call given a connection is lifted, and each evaluation admitted
  (the language's FN-11) publishes as COLL-7 says of `make_set_` and
  `make_dict_`. So it waits for both operands, but for an entry of a list
  whose entries take null: `xs + x` for a `list<i64?>` and an `x` that is not
  valid yet has a null as its last entry, for an `x: i64` as for an `x: i64?`
  (LIFT-5). Under `invalid: .identity`, `+`
  of two operands of one type gives the one that is valid (OPS-9). A
  collection and an entry are of two types, and have no such form. Nor have
  two lists of a fixed size, `list<T, N>`, whose sum is of another type
  (COLL-8): `.identity` rejects for them, as does a `+=` that adds an entry,
  and as does `+` of a struct with such a field (OPS-15), unless the program
  declares the `+` that gives a `list<T, N>`. `-` has no such form here, as
  neither type has a `neg_` (TADD-2): `difference` takes a set that is not
  valid as one with no members (SET-3). `xs += ys` gives what `xs = xs + ys`
  does: for a list and a set by ASG-4's candidates, and for a dictionary by
  ASG-3's default, which is also what `-=` is of a set and of a dictionary.
- **COLL-11.** Two values are one member of a set, or one key of a
  dictionary, as the language says: where they are of one type, two structs
  of one struct, and the same at every depth (TYPE-1), or, where the
  collection's type names the parts of its key, the same in exactly those
  (TYPE-25). Let `Share` and `Bond` inherit from `Instrument` and add no
  field to its `id`. A share and a bond of one `id` are then two members of
  a `set<Instrument>` and of a `set<Instrument with key {type, .id}>`, and
  one of a `set<Instrument with key {.id}>`. A `compare_` that a
  program declares for them does not count (OPS-12). `has`, `in_` and
  `remove` find what is held by any value of its key: where `low` and
  `high` have one `id`, `remove(held, high)` takes `low` out of `held`. An
  entry of a list is found by `==` (COLL-6).

  The value held is the one that came first, for as long as its key is
  there (TYPE-25, 4). Of two arguments with one key, `make_set_` and
  `make_dict_` hold the first as the member or the key, and `make_dict_`
  the last one's value under it. Of a key that both have, `a + b` holds
  `a`'s, and in a dictionary the value of `b` under it. `a - b` has none of
  the keys that `b` has, whichever value `b` holds, and what is left is
  `a`'s.

  A call that is lifted writes its collection whole at each evaluation, and
  a key that the node held before it then keeps its value (END-5). So where
  `b` alone had a key of `a + b` and `a` takes another value of it, the
  published sum goes on holding `b`'s.

## Examples

Accepted illustration, complete module. Its `len`, `has` and `remove` calls
and traces are core conformance (`collection_operations`), and so are its
rows of COLL-6, called as `in_(entry, values)` (`collection_membership`),
and those of SET-3 (`key_sets`). `hgl/` declares every name it calls; no
execution is claimed:

```hgl
module examples.collections

const fn count_items(values: list<f64>) -> i64 => len(values)

const fn known(limits: dict<str, i64>, name: str) -> bool => has(limits, name)

const fn closed_on(closed: set<date>, day: date) -> bool => has(closed, day)

const fn still_open(days: set<str>, closed: set<str>) -> set<str> =>
    difference(days, closed)

const fn without(limits: dict<str, i64>, name: str) -> dict<str, i64> {
    var rest = limits
    remove(rest, name)
    return rest
}

fn listed(limits: dict<str, i64>, name: str) -> bool => has(limits, name)

test a_row_for_each_rule {
    let limits: dict<str, i64> = {"ask": 101, "bid": 100}
    let unset: dict<str, i64?> = {"ask": null}
    let d: dict<str, i64> = {"a": 1}
    let d2: dict<tuple<str, i64>, bool> = {("a", 1): true}
    let weekend: set<str> = {"sat", "sun"}
    let sat: set<str> = {"sat",}
    let sun: set<str> = {"sun",}
    let none: set<str> = {,}
    let holidays: set<date> = {@2026-12-25,}

    # COLL-1
    assert count_items([1.5, 2.5, 4.0]) == 3
    assert len(limits) == 2
    assert len(weekend) == 2
    assert len("日本") == 2
    assert len("") == 0

    # COLL-2
    assert known(limits, "bid")
    assert !known(limits, "mid")
    assert has(unset, "ask")

    # COLL-3
    assert closed_on(holidays, @2026-12-25)
    assert !closed_on(holidays, @2026-12-26)

    # COLL-4
    assert without(limits, "bid") == {"ask": 101}
    assert without(limits, "mid") == limits
    assert len(limits) == 2
    var days = weekend
    remove(days, "sat")
    assert days == sun
    assert weekend == {"sat", "sun"}

    # SET-3
    assert still_open(weekend, sun) == sat
    assert still_open(sun, weekend) == none

    # COLL-5
    assert eval listed(
        limits: [{"bid": 100}, _, delta<dict<str, i64>>(removed: {"bid",})],
        name: ["bid", "ask", _],
    ) == [true, false, false]
    assert eval listed(limits: [{"bid": 100}, _], name: [_, "bid"]) == [_, true]

    # COLL-6
    assert ("a", 1) in d
    assert "a" in d
    assert !(("a", 2) in d)
    assert !(("b", 1) in d)
    assert ("a", 1) in d2
}
```

`"日本"` has two characters (COLL-1). `unset` has the key `"ask"`, which
holds null (COLL-2). `without` changes its own `rest`: `limits` has two
entries after both calls, and a name it has not gives it back whole;
`weekend` keeps the member `days` lost (COLL-4). `still_open` has the
members of its first set alone (SET-3). `listed` is evaluated in each of
the three cycles of its first trace, and publishes false in the third as
in the second. In its second trace the dictionary ticks in the first
cycle, where `name` is not yet valid: the call is not evaluated until
`name` ticks (COLL-5). In `d`, the pair `("a", 1)` and the key `"a"`
are both present, while `("a", 2)` has the wrong value and `("b", 1)`
the wrong key. In `d2`, `("a", 1)` is the key itself, so the same pair
selects the key candidate alone (COLL-6).

`has({1, 2, 3}, n)` asks a set, and `has({"a": 1}, name)` asks a
dictionary. Brackets are always a list (EXPR-9): `len([1, 2, 3])` counts a
list's entries, and `has([1, 2, 3], n)` has no candidate
(`operator.no_candidate`, COLL-3).

Deliberate source rejections: `has(values, 1)` for a `list<i64>`, which
has no candidate (`operator.no_candidate`, COLL-3); `in_(n, 7)`, as an `i64`
is no collection (`operator.no_candidate`, COLL-6); `remove(limits, name)`
in a graph whose `limits` is a connection (`connection.as_constant`,
COLL-5); and, each the language's, `remove(fixed, "a")` for a `let`
(`binding.immutable`) and `remove({"a": 1}, "a")`, whose dictionary is no
place (`argument.place`).

Accepted illustration of COLL-7, complete module. Its calls by name and
their traces are core conformance (`collection_construction`); the
literals that are these calls wait on
[hgl-compiler#1597](https://github.com/hhenson/hgl-compiler/issues/1597):

```hgl
module examples.collection_construction

fn both(bid: i64, ask: i64) -> set<i64> => make_set_(bid, ask)

fn one(entry: tuple<str, f64>) -> dict<str, f64> => make_dict_(entry)

test a_row_for_each_form {
    let pair: set<i64> = {1, 2}
    let last: dict<str, f64> = {"a": 1.0}
    let a1: dict<str, f64> = {"a": 1.0}
    let a2: dict<str, f64> = {"a": 2.0}
    let b2: dict<str, f64> = {"b": 2.0}

    assert make_set_(1, 2, 1) == pair
    assert make_dict_(("a", 2.0), ("a", 1.0)) == last
    assert eval both(bid: [1, _, 3, 2, _], ask: [_, 2, 1, _, 2]) == [
        _,
        delta<set<i64>>(added: {1, 2}),
        delta<set<i64>>(added: {3,}, removed: {2,}),
        delta<set<i64>>(added: {2,}, removed: {3,}),
        delta<set<i64>>(removed: {1,})
    ]
    assert eval one(entry: [("a", 1.0), ("a", 2.0), ("b", 2.0)]) == [a1, a2, b2]
}
```

`both` publishes nothing until both inputs are valid. In the third
cycle `{3, 1}` replaces `{1, 2}`, and in the fifth both inputs hold 2,
one member. `one(entry)` is the call by name given a pair as one
`tuple<str, f64>` connection, supplied only where the tuple is all
valid (FN-11). It writes its dictionary whole at each tick, so a key
that changes leaves no entry of the key it replaces. In a graph,
`{bid, ask}` and a lifted dictionary literal use these operators (EXPR-33).

Deliberate source rejections, each the language's (EXPR-9): `{1, 1}`, a
set written out with two entries that are one constant, where
`make_set_(1, 1)` is `{1,}`; and `{"a": 2.0, "a": 1.0}`
(`dict.duplicate_key`), where `make_dict_(("a", 2.0), ("a", 1.0))`
holds 1.0 under `"a"`.

Accepted illustration of COLL-11 and RED-7, complete module. Conformance
planned: the compiler accepts it, and no target writes a key by part yet
([hgl-compiler#3966](https://github.com/hhenson/hgl-compiler/issues/3966)).

```hgl
module examples.keys_by_part

struct Option {
    id: str
    strike: f64
}

const fn strikes(held: set<Option with key {.id}>) -> list<f64> {
    var found: list<f64> = []
    for what in held { append(found, what.strike) }
    return found
}

test the_first_value_is_held {
    let low = Option(id: "a", strike: 1.0)
    let high = Option(id: "a", strike: 2.0)
    let held: set<Option with key {.id}> = make_set_(low, high)
    let other: set<Option with key {.id}> = {high,}
    assert strikes(held) == [1.0]
    assert strikes(held + other) == [1.0]
    assert strikes(other + held) == [2.0]
    assert len(held - other) == 0

    assert held + other == other + held
    let rising: list<set<Option with key {.id}>> = [held, other]
    let falling: list<set<Option with key {.id}>> = [other, held]
    assert strikes(reduce{associative: true}(add_, rising)) == [1.0]
    assert strikes(reduce{associative: true}(add_, falling)) == [2.0]

    assert low != high && has(held, high)
    var rest = held
    remove(rest, high)
    assert len(rest) == 0

    let book: dict<Option with key {.id}, i64> = make_dict_((low, 1), (high, 2))
    let later: dict<Option with key {.id}, i64> = {high: 3}
    assert book[high] == 2
    let sum = book + later
    assert len(sum) == 1
    for what, count in sum {
        assert what == low
        assert count == 3
    }
}
```

Accepted illustration of COLL-8 to COLL-10, a fragment. Its cases are core
conformance (`collection_arithmetic`):

```hgl
test joined {
    let xs: list<i64> = [1, 2]
    assert xs + [3] == [1, 2, 3]
    assert xs + 3 == [1, 2, 3]
    assert xs == [1, 2]

    let pair: list<i64, 2> = [1, 2]
    let longer: list<i64, 3> = pair + 3
    assert longer == [1, 2, 3]
    let grown: list<i64> = pair + xs
    assert grown == [1, 2, 1, 2]

    let marks: set<i64> = {1, 2}
    let others: set<i64> = {2, 3}
    let all: set<i64> = {1, 2, 3}
    let mine: set<i64> = {1,}
    assert marks + others == all
    assert marks + 3 == all
    assert marks - others == mine

    let limits: dict<str, i64> = {"ask": 1, "bid": 2}
    let changes: dict<str, i64> = {"bid": 10, "mid": 3}
    let changed: dict<str, i64> = {"ask": 1, "bid": 10, "mid": 3}
    let kept: dict<str, i64> = {"ask": 1}
    let before: dict<str, i64> = {"ask": 1, "bid": 2}
    assert limits + changes == changed          # the right side's value
    assert limits - changes == kept             # by key alone

    var book = limits
    book += changes
    assert book == changed
    book -= changes
    assert book == kept
    assert limits == before                     # neither operand changes
}

fn with_changes(limits: dict<str, i64>, changes: dict<str, i64>) -> dict<str, i64> =>
    limits + changes
```

`with_changes` publishes nothing until both dictionaries are valid
(COLL-10).

Deliberate source rejections: `3 + xs`, `xs - ys` for two lists and
`limits + ("a", 1)` (`operator.no_candidate`), and `rows + []` for a
`list<list<i64>>` or a `list<list<i64>, 2>` and `groups + {,}` for a
`set<set<i64>>` (`operator.ambiguous`).
