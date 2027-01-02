# Mapping and reduction

Status: MAP-1 through MAP-12, RED-1 through RED-9 and SET-1 through SET-3
are agreed, but for the sentences of MAP-2, MAP-5, MAP-11, RED-2 and RED-8
that begin "Proposed:". `hgl/` declares the value candidates of RED-8 and
MAP-11. Those of MAP-11 do not yet take a call that gives a function whole
(hgl_core#804). MAP-2's three, the selection of a function given bare, stay
proposed with the language's GEN-34 and GEN-35. `hgl/` declares `map` and
`reduce` and defines their fixed-size candidates and the value candidates.
The temporal candidates for nullable combiners over growing lists await
hgl-compiler#3672. In a graph a lifted value candidate reads the growing
list whole (FN-12). A gap in a list of `i64` fails the read and one in
a list of `f64` gives NaN instead of the null RED-2 calls for.
The other candidates declare native implementation obligations. `hgl/`
declares `keys` and `difference`, and not yet `union` or `intersection`. The
properties of `add_` and `mul_` are declared under RED-7. The fixed-size
bodies follow RED-2 for invalid positions and nullable combiners, but that
they still give a nullable combiner null for a struct, a tuple or a
fixed-size list that cannot be read whole.

## Scope and API

`map` applies a function to each key of dictionaries, to each member of a
set, or to each position of lists, as a child of its own. `reduce` combines
a collection's members into one value. The
[language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/functions-and-phases.md)
says how a parameter takes a function (FN-17), how a pack is declared for
that function's call (FN-8), how a declaration takes configuration in
braces (FN-18), and how a pack is read, made by a loop and given to a call
(FN-19). A loop makes no child for a member that comes and goes
while the program runs (CTRL-7): these operators do.

| Core API | Contract |
| --- | --- |
| `map{key, join, keys}(f, args...)` | One child of `f` for each key, each member, or each position |
| `reduce{associative, commutative}(f, items, zero)` | The members of `items` combined by `f` |
| `keys(dictionary)` | The set of a dictionary's keys |
| `union(a, b)`, `intersection(a, b)` | The members either set has, and those both have |
| `difference(a, b)` | The members the first set has and the second has not |

```hgl
export enum Join { inner, outer, left }

# The operator: a function, then that function's own arguments.
export operator map<R, C, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> C

# Keyed: at least one argument is a dictionary of its parameter's type,
# and every argument is that or its parameter's own type.
native impl fn map<K, R, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
    keys: set<K>? = null,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> dict<K, R>
    requires any arg in arg_keys(As) { As[arg] == dict<K, Ps[arg]> }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], dict<K, Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == K)

# Keyed, for a parameter of `T?` given a `T` or a dictionary of `T`: a
# call the first keyed candidate does not take.
native impl fn map<K, R, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
    keys: set<K>? = null,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> dict<K, R>
    requires any arg in arg_keys(As) { As[arg] in {dict<K, Ps[arg]>, dict<K, strip_null(Ps[arg])>} }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], strip_null(Ps[arg]),
                                                   dict<K, Ps[arg]>, dict<K, strip_null(Ps[arg])>} }
          && !each arg in arg_keys(As) { As[arg] in {Ps[arg], dict<K, Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == K)

# Keyed, for a call that splits a set (MAP-2): two more, in
# hgl/native/mapping.hgl.

# By position: the same of a list.
native impl fn map<R, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> list<R>
    requires any arg in arg_keys(As) { As[arg] == list<Ps[arg]> }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)

# By position, for a parameter of `T?` given a `T` or a list of `T`.
native impl fn map<R, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> list<R>
    requires any arg in arg_keys(As) { As[arg] in {list<Ps[arg]>, list<strip_null(Ps[arg])>} }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], strip_null(Ps[arg]),
                                                   list<Ps[arg]>, list<strip_null(Ps[arg])>} }
          && !each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)

# Keyed, for a function that gives no result: a child for each key, and no
# result of the map (MAP-10).
native impl fn map<K, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
    keys: set<K>? = null,
}(f: fn(...{Ps}), args: ...{As for f without key})
    requires any arg in arg_keys(As) { As[arg] == dict<K, Ps[arg]> }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], dict<K, Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == K)

# The same, for a parameter of `T?` given a `T` or a dictionary of `T`.
native impl fn map<K, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
    keys: set<K>? = null,
}(f: fn(...{Ps}), args: ...{As for f without key})
    requires any arg in arg_keys(As) { As[arg] in {dict<K, Ps[arg]>, dict<K, strip_null(Ps[arg])>} }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], strip_null(Ps[arg]),
                                                   dict<K, Ps[arg]>, dict<K, strip_null(Ps[arg])>} }
          && !each arg in arg_keys(As) { As[arg] in {Ps[arg], dict<K, Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == K)

# Keyed, for a call that splits a set, and a function that gives no result:
# two more, in hgl/native/mapping.hgl.

# By position, for a function that gives no result (MAP-10).
native impl fn map<...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}), args: ...{As for f without key})
    requires any arg in arg_keys(As) { As[arg] == list<Ps[arg]> }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)

# The same, for a parameter of `T?` given a `T` or a list of `T`.
native impl fn map<...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}), args: ...{As for f without key})
    requires any arg in arg_keys(As) { As[arg] in {list<Ps[arg]>, list<strip_null(Ps[arg])>} }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], strip_null(Ps[arg]),
                                                   list<Ps[arg]>, list<strip_null(Ps[arg])>} }
          && !each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg]>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)

# By position, over lists of one fixed size: written in HGL. One call of
# `f` for each position, each given a pack made from `f`'s own parameters.
impl fn map<R, N, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> list<R, N>
    requires any arg in arg_keys(As) { As[arg] == list<Ps[arg], N> }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg], N>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)
{
    return [for i in 0..<N:
        f(...{for arg in arg_keys(Ps):
            if arg == key { i }
            else if arg in arg_keys(As) { at_position<Ps[arg]>(args[arg], i) }})]
}

# A child with no result still runs at every fixed position (MAP-10).
impl fn map<const N: i64, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}), args: ...{As for f without key})
    requires any arg in arg_keys(As) { As[arg] == list<Ps[arg], N> }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg], N>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)
{
    for i in 0..<N {
        f(...{for arg in arg_keys(Ps):
            if arg == key { i }
            else if arg in arg_keys(As) { at_position<Ps[arg]>(args[arg], i) }})
    }
}

# The two fixed-size candidates again, for a parameter of `T?` given a `T`
# or a list of `T`: a call the first candidates do not take. Their bodies
# are the first candidates'.
impl fn map<R, N, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}) -> R, args: ...{As for f without key}) -> list<R, N>
    requires any arg in arg_keys(As) { As[arg] in {list<Ps[arg], N>, list<strip_null(Ps[arg]), N>} }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], strip_null(Ps[arg]),
                                                   list<Ps[arg], N>, list<strip_null(Ps[arg]), N>} }
          && !each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg], N>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)

impl fn map<const N: i64, ...Ps, ...As, const key: str = "key">{
    const join: Join = .inner,
}(f: fn(...{Ps}), args: ...{As for f without key})
    requires any arg in arg_keys(As) { As[arg] in {list<Ps[arg], N>, list<strip_null(Ps[arg]), N>} }
          && each arg in arg_keys(As) { As[arg] in {Ps[arg], strip_null(Ps[arg]),
                                                   list<Ps[arg], N>, list<strip_null(Ps[arg]), N>} }
          && !each arg in arg_keys(As) { As[arg] in {Ps[arg], list<Ps[arg], N>} }
          && (!(key in arg_keys(Ps)) || Ps[key] == i64)

# One argument at one position: its entry where it is split, itself where
# it is whole, a function included (FN-17). The selection is built in: a
# compiler selects it by type. Not exported.
operator at_position<P, A>(arg: A, const at: i64) -> P

# What the selection does not take: a `T`, or a list of `T`, for a
# parameter of `T?` (MAP-2).
impl fn at_position<T, N>(arg: list<T, N>, const at: i64) -> T? => arg[at]
impl fn at_position<T>(arg: T, const at: i64) -> T? => arg

# The operator: a function of what is accumulated and a member.
export operator reduce<L, R, C,
    const associative: bool = associative(f),
    const commutative: bool = commutative(f),
>(f: fn(L, R) -> L, items: C, zero: L? = null) -> L

# Tree, over a list: the members in order, in any grouping.
native impl fn reduce<V, const associative: bool = associative(f)>(
    f: fn(V, V) -> V, items: list<V>, zero: V? = null) -> V
    requires associative

# Tree, over a set or a dictionary's values: in any order and grouping.
native impl fn reduce<V,
    const associative: bool = associative(f),
    const commutative: bool = commutative(f),
>(f: fn(V, V) -> V, items: set<V>, zero: V? = null) -> V
    requires associative && commutative

native impl fn reduce<K, V,
    const associative: bool = associative(f),
    const commutative: bool = commutative(f),
>(f: fn(V, V) -> V, items: dict<K, V>, zero: V? = null) -> V
    requires associative && commutative

# Ordered, over a list: a fold from the zero, which it requires.
native impl fn reduce<L, R, const associative: bool = associative(f)>(
    f: fn(L, R) -> L, items: list<R>, zero: L) -> L
    requires !associative

fn input_is_valid<V>(value: V) -> bool {
    when valid([]) { return valid(value) }
}

# Fixed-size tree (RED-2, RED-3). The bodies in hgl/core/mapping.hgl
# forward the non-null zero when there is no valid member. A gap alone
# does not hold back a pair (FN-11, FN-12).
impl fn reduce<V, N, const associative: bool = associative(f)>(
    f: fn(V, V) -> V, items: list<V, N>, zero: V? = null) -> V
    requires associative && N != 0

impl fn reduce<V, N, const associative: bool = associative(f)>(
    f: fn(V, V) -> V, items: list<V, N>, zero: V? = null) -> V
    requires associative && N == 0

fn ordered_reduction_ready<L, R>(accumulated: L, member: R) -> bool {
    when valid([]) { return valid(accumulated) && valid(member) }
}

fn reduce_ordered_member<L, R>(f: fn(L, R) -> L, accumulated: L, member: R) -> L {
    return if ordered_reduction_ready(accumulated, member) {
        f(accumulated, member)
    } else { accumulated }
}

# A fixed-size ordered fold starts at zero and skips invalid members.
impl fn reduce<L, R, N, const associative: bool = associative(f)>(
    f: fn(L, R) -> L, items: list<R, N>, zero: L) -> L
    requires !associative
{
    var accumulated = zero
    for member in items { accumulated = reduce_ordered_member(f, accumulated, member) }
    return accumulated
}

fn reduce_ordered_nullable_member<L, R>(f: fn(L, R?) -> L, accumulated: L, member: R) -> L {
    let value = nullable_reduction_member(member, accumulated)
    return if input_is_valid(accumulated) { f(accumulated, value) } else { accumulated }
}

# A nullable combiner over nonnullable members receives every position.
impl fn reduce<L, R, N, const associative: bool = associative(f)>(
    f: fn(L, R?) -> L, items: list<R, N>, zero: L) -> L
    requires !associative
{
    var accumulated = zero
    for member in items {
        accumulated = reduce_ordered_nullable_member(f, accumulated, member)
    }
    return accumulated
}

# The member, or null while it is not valid. `wake` is another input that can
# wake the position for its first publication. Not exported: core's HGL has
# its candidates, in hgl/core/mapping.hgl.
operator nullable_reduction_member<V>(member: V, wake: signal) -> V?

fn reduce_tree_nullable_pair<V>(f: fn(V?, V?) -> V?, left: V?, right: V?) -> V? {
    # The next pair waits for the preceding pair to publish, including null.
    return if input_is_valid(left) { f(left, right) } else { left }
}

impl fn reduce<V, N, const associative: bool = associative(f)>(
    f: fn(V?, V?) -> V?, items: list<V, N>, zero: V? = null
) -> V?
    requires associative && N != 0
{
    # A list tick supplies a null even for a position that has never published.
    var accumulated = nullable_reduction_member(items[0], items)
    for i in 1..<N {
        accumulated = reduce_tree_nullable_pair(f, accumulated, nullable_reduction_member(items[i], items))
    }
    return accumulated
}

# The laws `reduce` reads (the language's GEN-9), added to the operators
# core has.
export operator add_<L, R, O>(lhs: L, rhs: R) -> O
    properties<i64> { associative, commutative, identity = 0 }
    properties<f64> { associative, commutative, identity = -0.0 }
export operator mul_<L, R, O>(lhs: L, rhs: R) -> O
    properties<i64> { associative, commutative, identity = 1 }
    properties<f64> { associative, commutative, identity = 1.0 }

export operator keys<K, V>(dictionary: dict<K, V>) -> set<K>
export operator union<T>(a: set<T>, b: set<T>) -> set<T>
export operator intersection<T>(a: set<T>, b: set<T>) -> set<T>

# For two ordinary sets, and in a graph where an argument is a connection.
export operator difference<T>(a: set<T>, b: set<T>) -> set<T>
native impl const fn difference<T>(a: set<T>, b: set<T>) -> set<T>
native impl fn difference<T>(a: set<T>, b: set<T>) -> set<T>
```

The candidates over lists of a fixed size are written in HGL, and the
rest are native. Each form has a second candidate for a parameter of `T?`
given a `T` or a collection of `T` (MAP-2). Its `requires` names that `T`
as `strip_null(Ps[arg])` (the language's GEN-3, GEN-10), and its `!each`
conjunct leaves to the first candidate every call that one takes, so no
call has two. The keyed form has the same pair again for a call that
splits a set (MAP-2), once for a function with a result and once for one
without. [`hgl/native/mapping.hgl`](../hgl/native/mapping.hgl) declares
these four and has their exact `requires`. The first `any` there gives K
(the language's GEN-10b), and the second asks for a set that is split, which
the other pair never takes.
`at_position` is core's own: an operator is private unless
exported (the language's UNIT-3). A compiler selects it by type, giving
an argument of type `P` whole and one of type `list<P, N>` its entry at
`at` (MAP-2). No candidate could give a whole function, which a candidate
would take as a value and return (FN-17). Its two candidates take what
the selection does not: a `T`, or a `list<T, N>` read at `at`, for a `P`
of `T?`.

## Rules

### Mapping

- **MAP-1.** `map` has three collection forms. In the keyed form every argument
  that is split is a dictionary or a set, and the result is a `dict<K, R>`.
  In the form by position every argument that is split is a list, and the
  result is a `list<R>`; where the lists are of one fixed size,
  `list<P, N>`, the result is a `list<R, N>`. A call that splits arguments
  of two of those forms has no candidate. `keys` is the keyed form's alone.
  The candidate over lists of a fixed size is written in HGL: it calls `f`
  once for each position, where the graph is built.
- **MAP-2.** The arguments after `f` are those of `f`'s own call,
  positional or named (the language's FN-8). One whose type is its
  parameter's type is given whole to every child. One that is a
  `dict<K, P>`, a `list<P>`, or a `list<P, N>`, for a parameter of type `P` is split: each
  child reads the entry of its own key, or position. A `set<K>` for a
  parameter that is a K or an `atomic<K>` is split too. It reads as the
  dictionary that has each member as the entry of its own key, `{"a", "b"}`
  as `{"a": "a", "b": "b"}`, and the rules of the keyed form hold of it as
  of that dictionary. So a child reads there the member that the set holds
  under its key, and that input ticks as the child starts or, later, as the
  member enters. A `set<K>` for a parameter that is a `set<K>` is given
  whole. The types are exact, as a dictionary's are: with
  `struct Leaf : Thing` a `set<Leaf>` is not split for a `Thing`, nor for an
  `atomic<Thing>`. Where the set goes by a part of a struct,
  `set<Option with key {.id}>`, the parameter is an `Option` or an
  `atomic<Option>`, and the result a `dict<Option with key {.id}, R>` (the
  language's TYPE-25). Two such sets can hold two options of one `id`: a
  call that splits both gives the child each set's own. Proposed: a
  function given bare as `f`, an operator or a generic function, prefers the member
  type of a dictionary or list and the whole type of any other argument
  (FN-17, GEN-34, GEN-35), so `map(add_, a, b)` over two `list<i64, N>` selects
  `add_`'s candidate for two `i64`. Proposed: where a more specific member
  choice contradicts the call's known types, the best compatible choice
  may pass a collection whole. At least one argument still splits (MAP-3).
  Proposed: a set gives a function given bare no member type. It is split
  where the function's declaration, generic arguments written or the result
  expected make its parameter a K or an `atomic<K>`. With
  `wide<T>(x: T) -> i64` and `wanted` a `set<str>`, `map(wide, wanted)` has
  no candidate, and `map(wide<str>, wanted)` and
  `map(fn(id: str) => wide(id), wanted)` have one.
  A caller can also select a whole argument directly by writing the
  function's generic arguments. For a fixed-size list, each position
  selects from the forwarded arguments. A split argument supplies its
  entry at that position. A whole argument supplies the original
  argument, including a function for a child parameter that takes it
  (FN-17). A parameter of `T?` also takes a `T` whole, and splits a
  `dict<K, T>`, a `list<T>` or a `list<T, N>`, and a `set<K>` where T is a K
  or an `atomic<K>`, as a call gives a `T` to a parameter of `T?`:
  `map(sum_or, xs, ys)`, with
  `sum_or(a: i64?, b: i64?)`, takes two `dict<str, i64>`. A member is
  never narrowed: a function of `i64` over a `dict<str, i64?>` has no
  candidate.
- **MAP-3.** At least one argument is split, which each candidate's `any`
  requires. A call in which every argument is whole has no candidate,
  with `keys` given or not.
- **MAP-4.** The key type K is the member type of `keys`, where `keys` is
  given. Otherwise it is that of the first split argument, in the order of
  `f`'s parameters: the key type of a dictionary, or the member type of a
  set. Every split dictionary has that key type and every split set that
  member type, and a call that splits one with another has no candidate. A
  set given whole gives no K: with `after(all: set<i64>, id: str)`, the
  children of `map(after, sizes, wanted)` go by the `str` of `wanted`.
  The parts that a key goes by belong to its type (the language's TYPE-25),
  so a call that splits a `dict<Option with key {.id}, f64>` with a
  `dict<Option with key {type, .id}, f64>` has no candidate. The parameter
  of `f` that takes the key is without them, an `Option` (MAP-9).
- **MAP-5.** In the keyed form the key set is `keys`, where given.
  Otherwise it is the join of the key sets of the split arguments, where
  that of a set is the set itself: `.inner`, the keys every one has;
  `.outer`, the keys any has; `.left`, the keys of the first, in the order
  of `f`'s parameters. The default is `.inner`. So a set alone is the key
  set, and beside a dictionary `map(valued, wanted, sizes)` has the keys
  both have.
  Proposed: A supplied `keys` connection that is not valid gives no keys,
  and one that publishes null uses the join until it next publishes a set.
  Where two split arguments hold two values of one key (TYPE-25), the key
  of the child, and of its entry in the result, is that of the first
  argument, in the order of `f`'s parameters, that has the key as the child
  starts. Where the key set is `keys`, it is the value that `keys` holds
  then. It stays while the child lives, also where the key set changes from
  the join to `keys` or back.
- **MAP-6.** In the form by position the positions are `0` to `n - 1`,
  where `n` is the join of the split lists' lengths: `.inner`, the
  shortest; `.outer`, the longest; `.left`, the first's. Lists of a fixed
  size share one `N`, which is `n`: the join has nothing to choose.
- **MAP-7.** There is one child of `f` for each key in the key set, or each
  position. A child starts in the cycle its key enters and stops in the
  cycle it leaves. When a key or position leaves, the child stops
  without another evaluation. In `stop` it sees each input as it is in
  that cycle (the language's TIME-5). A split input is invalid if its
  argument has lost the key or position, even under `.inner`. That holds
  of a split set too: when a member leaves, its child reads that input as
  invalid in `stop`, while the parameter that `key` names keeps the key
  (MAP-9). The guarantee in MAP-8 concerns keys and positions still in the
  join.
  Other inputs keep their own values and changes. For example, if
  `keys` drops a key as a dictionary first supplies its price, the
  child can read that price in `stop`.

  A key that leaves and enters again in a later cycle has
  a new child, with fresh state. Removing and restoring a held key in
  one cycle leaves it out of the key set's delta (END-5), so the child
  keeps its state. An update of an entry keeps the
  child.

  Over lists of a fixed size there is no child graph, and so no host (the
  language's TIME-2). The `N` calls of `f` are made where the graph is
  built (MAP-1), and their nodes are nodes of that graph and live as long
  as it does. Equal calls in two of them are one node (the language's
  FN-3). Where a rule of this chapter speaks of the child of a position,
  it means the call for that position there.
- **MAP-8.** A child sees a split input as invalid while that
  argument lacks the key or position. This can happen with `.outer`,
  `.left` or explicit `keys`. A split set that lacks the key gives an
  invalid input in the same way, until the member enters. Where the
  `.inner` join chooses the keys or positions, each split argument has them
  all. A key's entry,
  or a position within the bounds of a fixed or growing list, can
  still hold no value: another `map` gives such an entry until its
  child publishes (MAP-10). The input is then invalid under any join.
  Clearing the entry or position leaves the child running while the
  key or position remains in the join (MAP-5, MAP-6, MAP-7).
  When another input wakes the child, a lifted value function takes
  null for an invalid input at a parameter of `T?` with no default
  (the language's FN-11). A required parameter of `T` waits.
  With `xs` as `{"x": 1, "y": 2}` and `ys` as `{"y": 10}`,
  `map{join: .outer}(sum_or, xs, ys)` publishes `{"x": 1, "y": 12}`.
  A node sees the invalid input and can distinguish it from a
  published null (END-1, END-4). The
  [growing list cases](../tests/conformance/runtime/growing_list_map.hgl)
  check both observations at the same position.
- **MAP-9.** Where `f` has a parameter of the name `key` gives, `"key"`
  unless the call says otherwise, that parameter is the child's key: a
  connection of K, or of `i64` for a position, which publishes once, in
  the cycle the child starts. No argument is given for it. So an `f` whose
  only parameter is `key: str` has none left for a split argument, and
  `map{key: "k"}(f, wanted)` gives it the members of a `set<str>`. That
  parameter is no `atomic<K>`. A child that asks a service by a struct key
  (the language's SVC-42) takes it from the key set, split beside the
  dictionary: `map(of, keys(book), book)`, with
  `of(pair: atomic<Pair>, size: i64)`.

  Where a temporal candidate is selected over dictionaries, sets or growing
  lists, an `f` that declares that parameter `const` rejects
  (`connection.as_constant`). Over lists of a fixed size the position is
  known where the graph is built, so `const key: i64` takes it. MAP-11 says
  which calls take a value candidate, whose key is a value.
- **MAP-10.** An operator that starts a child graph for each key and
  returns the children's results has one entry for each live child.
  The key enters `keys(result)` when the child starts and leaves when
  it stops, even if the child never publishes (MAP-7, SET-1).
  The entry is invalid until the child publishes. If its result loses
  its value, the same entry is invalid until the next publication.
  A reader that already selects it follows the same endpoint through
  that gap (the language's TIME-10).

  A child may give a reference (the language's FN-16), as where `f`
  returns the result of a node marked `-> ref` (FN-7). Its entry then
  observes the endpoint designated, as an ordinary reader of that result
  does (END-10). The entry holds what that endpoint holds, and publishes
  where that endpoint publishes, though the child does not run in that
  cycle. END-3 says which entries have an update in the result's delta.
  Each entry is judged by what it held itself. Two children that go on
  designating one endpoint both have an update where that endpoint's delta
  names a change.

  Where a child comes to designate another endpoint that holds a value,
  its entry ticks, and the result with it, whether or not the endpoint
  publishes in that cycle. The entry's delta goes from what it held
  before to what it holds now. A value that publishes whole, as a scalar
  does, is in `updated`, an equal one too. Any other key is in `updated`
  only where that delta names a change or the entry becomes valid. So
  where `"x"` moves between two sets that both hold `{7,}`, the result
  ticks and its delta does not name `"x"`. That holds too where the set
  it moves to comes to hold `{7,}` in that same cycle, though a key that
  followed that set already is in `updated`. Where the endpoint the child
  now designates holds no value, or the designation is empty, the entry
  is not valid. If it was valid before, its key is in `removed` where
  another entry is valid at the end of the cycle. Where none is, the
  dictionary is invalid and has no delta (END-4). A repeat of the
  designation gives nothing.

  A whole read omits invalid entries (TIME-1). When a price clears and
  another remains, the dictionary's delta names the first key in
  `removed` (TIME-7). The key still belongs to the result. A second
  `map` whose key set still includes it keeps its child. With entries
  but none valid, the dictionary is invalid. A published empty
  dictionary is valid (TIME-9).

  For `map`, MAP-5 to MAP-7 give the children. A list result likewise
  has a position for each child from its start. Each entry holds what
  its child publishes. Where `f` gives no result, `map` gives none.
  A failure that leaves a child is a failure of the `map`, as one
  that leaves any node of its graph is.
- **MAP-11.** `map` has value candidates too, one beside each form of MAP-1
  whose `f` gives a result. Each takes `f` as a `const fn` (the language's
  GEN-6j). A value function so writes `map(mul_, prices, 2.0)`. In a graph a
  call with a connection keeps the temporal candidate (the language's GEN-5o).
  The result holds `f`'s result for each key, or each position, of the join
  that MAP-5 and MAP-6 give. `key`, `join` and `keys` mean what they do in a
  graph, and the parameter that `key` names takes the key, or the position, as
  a value (MAP-9). A parameter of a value function is no `atomic` (the
  language's FN-1), so a set is split for a K alone. A split argument that
  lacks the key or the position gives
  null to a parameter of `T?`, also where that parameter has a default: the
  default stands for an argument that the call leaves out. In a graph it
  stands for an invalid input too (MAP-8, the language's FN-11).
  Proposed: at any other parameter the read of
  that entry fails, and the call with it, with the code of a strict read:
  `value.missing_key` for a key, and `value.index_out_of_range` for a position.
  Proposed: no `join`, and no `keys` of a map by key, rejects a call because an
  entry may be missing: `map{keys: wanted}(scaled, prices, 2.0)` needs no `T?`
  where `prices` has every key of `wanted`. Proposed: in a graph a call with no
  connection selects the value candidate (the language's GEN-5o), so it fails
  in the same way when the graph is built, where a call with a connection
  leaves the child waiting (MAP-8). A failure of `f` is a failure of the call.
  Proposed: an `f` that gives no result has no value candidate: value code
  writes a loop.
- **MAP-12.** The members of one `map` have no order among themselves in a
  cycle, except that over lists of a fixed size the ranks of the graph
  around them order the nodes of the calls (item 1).

  1. The order in which its children start, evaluate and stop in a cycle
     is the implementation's. It may change from cycle to cycle, and they
     may run at the same time. That holds over a dictionary, over a set and
     over a growing list. Over lists of a fixed size the nodes of the calls have
     the ranks of the graph around them (MAP-7).
  2. Where two fail in one cycle and no rule orders the two failures,
     either may be the one that is reported and, where both are failures in
     evaluation, the one that a capture around the `map` gives (the
     language's ERR-17). A failure in start or stop escapes every capture
     (the language's ERR-8). Over lists of a fixed size a failure in
     evaluation at a lower rank comes before one at a higher rank, and is
     the one reported or captured. The other members may have run in that
     cycle or not, and what they completed stands.
  3. Each record that a member logs (CAP-2) and each line that it prints
     (DBG-7) is whole. The order of those of two members is not said, but
     for this: over lists of a fixed size, what a node of a lower rank
     writes as it evaluates comes before what one of a higher rank does,
     whichever positions they are of (item 1, the language's TIME-2).
  4. What members see of each other's `put` is as CAP-6 says.

  When the run ends a `map` with child graphs stops its members at its own
  place (CRUN-6), in an order that is not said. Over lists of a fixed size
  the nodes of the calls stop as the other nodes of the graph around them
  do. Expected observation: where `shown` is a graph that prints its `i64`
  with `debug_print("{}", x)` and returns it, `map(shown, prices)` with
  `{"a": 1, "b": 2}` prints the lines `1` and `2` in that cycle, in either
  order.

### Reduction

- **RED-1.** `items` is a `list<R>`, a `list<R, N>`, a `set<R>`, or a
  `dict<K, R>`, whose values are what is reduced. `f` combines what has
  been accumulated, an `L`, with a member, an `R`, and gives an `L`.
- **RED-2.** Only members that are valid are reduced, in a list of a
  fixed size as in every other collection. The ordered form passes over
  a position that is not valid: what has been accumulated goes on
  unchanged. In the tree form a pair of which one side alone is valid
  gives that side, and `f` combines two that are valid. With no valid
  member, the result is `zero`, where given, and is otherwise not valid.
  Whether a member is valid is asked of the members, and not of what `f` has
  given: where `f` waits for a valid member to be whole and has given nothing
  yet, the result is not `zero`. Proposed: nor is it the members beside those
  `f` waits for, whatever the grouping (RED-3): the reduction waits too.
  An `f` that was given whole members and has no result, as one that
  invalidates its result, does not wait: its side of the next pair is not
  valid, and that pair gives the other side.
  When a member ceases to be valid, the result is that of the members
  that remain. A step runs while both its accumulator and member are valid.
  A step that stops starts again with fresh callback state. A function
  that takes the member type as nullable,
  `fn(L, R?) -> L` over a list of `R` or `fn(V?, V?) -> V?` over a list
  of `V`, is given every position, one that is not valid as null, and
  nothing is passed over for it: `fn(i64, i64?) -> i64` so reduces a
  `list<i64, 3>`. A member of which one part has a value and another has none
  is valid (the language's TIME-9) and is given as it is. One that has parts
  left and a value in none of them is not valid, as a growing list that
  shrinks until only gaps are left. An empty list or dictionary has no part
  left and is valid: it is a member, and `f` combines it. `reduce` does not
  test that a member is whole. A value function
  takes it as any lifted call does (the language's FN-12): given a struct, a
  tuple or a fixed-size list, it is not evaluated until that is whole. Over a list whose members are themselves
  nullable, `list<i64?, 3>`, the function takes the member type as it is: a
  member that holds null is valid and is given, and a position that is not
  valid is passed over.
- **RED-3.** The tree form combines the members in whatever grouping the
  implementation chooses. Its candidates take a function of one type,
  `fn(V, V) -> V`, and require `associative`. That option is
  `associative(f)` unless the call gives it: true where `f` is an operator
  that declares `associative` for V, and false for any other function. A
  call says `{associative: true}` of a function that declares nothing, and
  `{associative: false}` to take the ordered form whatever `f` declares.
  Over a list of a fixed size the tree form folds in position order from
  the first member that is valid, and does not combine a `zero` (RED-6). A
  list of no positions has no member: the result is `zero`, where given, and
  is otherwise not valid (RED-2). Over a fixed-size list the nullable
  tree starts on the list's first publication and takes no part of
  `zero`. It rejects a fixed-size list of no positions. In value code
  an empty growing list gives `zero` where given (RED-8).
- **RED-4.** Over a `set` or a `dict`, which have no order, the
  candidates require `commutative` too, which is `commutative(f)` unless
  the call gives it. A call that meets neither has no candidate, and
  neither has one whose `L` and `R` differ: only the tree form reduces a
  `set` or a `dict`.
- **RED-5.** The ordered form is the candidate that requires
  `!associative`, over a list. It folds the valid positions in order, from
  `zero`: `f(f(f(zero, x0), x1), x2)`. Its `zero` has no default: a call
  that leaves it out rejects. While `zero` is not valid there is no
  result, whatever `f` reads. Over a growing list, a withdrawn member that
  returns starts its callback with fresh state.
- **RED-6.** A `zero` given to the tree form is an identity of `f`:
  `f(zero, x)` and `f(x, zero)` are `x`. Whether the implementation
  combines it with the members is therefore not observable.
- **RED-7.** Core declares `associative`, `commutative` and an identity for
  `add_` and for `mul_`, over `i64` and over `f64`. The `f64` identity for
  `add_` is `-0.0` so that adding it preserves either sign of zero (NUM-2).
  Over `f64` the grouping the tree form chooses can change the last digits
  of a result. The declaration is a contract (GEN-9). A caller that needs
  one grouping asks for the ordered form. `+` of two lists, two sets or two
  dictionaries (COLL-8) is associative. Of two sets it is commutative by `==`,
  which compares keys. Where the two hold different values of one key, the
  sum holds the left's (COLL-11), so a reduction given `commutative: true`
  may hold either. It is not commutative
  of two dictionaries, where the right side's value is kept. Core declares
  none of these laws, since a property clause names no generic type (the
  language's GEN-9a). So `reduce(add_, rows, [])` over a `list<list<i64>>`,
  where a `list<i64>` is asked for, joins the rows by the ordered form, and
  `reduce{associative: true}(add_, rows)` asks for the tree form. The type
  asked for is the zero's, since `[]` alone gives none (the language's
  EXPR-9): with a `list<list<i64>>` asked for, each row is an entry (COLL-8)
  and the result is `rows` again, and with nothing asked for the call rejects
  (`operator.no_candidate`). A zero with a type of its own,
  `let none: list<i64> = []`, says the same as the type asked for.
- **RED-8.** `reduce` has value candidates too, one beside each form of RED-3
  and RED-5, over the same collections. Each takes `f` as a `const fn` (the
  language's GEN-6j), and the laws select between the forms as they do in a
  graph. Every member of an ordinary collection is there to be reduced, so
  nothing is passed over. With no member the result is `zero`, where given.
  Proposed: with no member and no `zero` the call fails, with the code
  `value.index_out_of_range` of a read of a list's first entry where there is
  none. A `zero` of null given to the tree form counts as none given, in a
  graph too. The ordered form starts from the `zero` it is given, null where
  `L` takes null.
- **RED-9.** Each step of a `reduce` in a graph is a child graph (the
  language's TIME-2).

  1. A step runs after the steps whose result it takes. So the ordered
     form runs its steps in order. Between two other steps no order is
     promised, as between two members of a `map` (MAP-12, CAP-6).
  2. Over a growing list, a set or a dictionary the steps run at the rank
     of the `reduce`. Over a list of a fixed size each step is a branch of
     an `if` that core writes, and has a host of its own.

  Expected observation: a combiner that prints its second argument, under
  `{associative: false}` over the growing list `[1, 2, 3]`, prints 1, 2
  and 3 in that order.

### Key sets

- **SET-1.** `keys(dictionary)` is the set of the keys the dictionary has.
  As a connection it changes as keys are added and removed. It includes
  a live child's key even when the entry is invalid (MAP-10). A change
  to an entry's value alone leaves the set silent.
- **SET-2.** `union(a, b)` has the members either set has, and
  `intersection(a, b)` those both have. An input that is not valid is
  taken as a set with no members: `union` then has the other's members,
  and `intersection` none. Either input wakes a temporal call. At the
  first wake it publishes the result, even when empty. The empty set
  then becomes valid and wakes its readers (TIME-7). In each later
  cycle the call publishes once if the resulting membership changes
  and is silent otherwise. COLL-11 says when two values are one member.
  Where the inputs hold two values of one key (TYPE-25), the result takes
  `a`'s as the key enters it, or `b`'s where `a` has not the key. That value
  stays while the result has the key: a `union` that has it from `b` goes on
  with `b`'s as `a` takes the key too, and as `b` then loses it.
- **SET-3.** `difference(a, b)` has the members `a` has and `b` has not.
  It has a value candidate and a temporal candidate (the language's
  GEN-5, R8). A call given two ordinary sets selects the value candidate,
  in a graph as in value code. A call in a graph where an argument is a
  connection selects the temporal candidate, which takes an ordinary set
  beside it as a constant (FN-3): the call is not lifted. The temporal
  candidate takes an input that is not valid as SET-2 does, as a set with
  no members: with `a` not valid it has none, and with `b` not valid it
  has `a`'s. Its wakes and publications follow SET-2. If `b` first gives
  `{"sat",}` while `a` is invalid, the call publishes a valid empty set.
  When `a` then gives `{"mon", "sat"}`, the call adds `mon`. A member of
  the result is the value that `a` holds as the member enters, also where it
  enters because `b` has lost its key (COLL-11). It then stays while the
  result has the key, as in SET-2: a switch of `a` to a set that has the
  same keys, with other values, gives no tick.

## Examples

Accepted illustration, complete module:

```hgl
module examples.mapping

fn scaled(price: f64, factor: f64) -> f64 => price * factor

fn labelled(key: str, price: f64) -> str => key

fn spread(bid: f64, ask: f64) -> f64 => ask - bid

fn all_scaled(prices: dict<str, f64>, factor: f64) -> dict<str, f64> =>
    map(scaled, prices, factor)

fn all_labelled(prices: dict<str, f64>) -> dict<str, str> =>
    map(labelled, prices)

fn spreads(bids: dict<str, f64>, asks: dict<str, f64>) -> dict<str, f64> =>
    map(spread, bids, asks)

fn wanted_spreads(bids: dict<str, f64>, asks: dict<str, f64>, wanted: set<str>) -> dict<str, f64> =>
    map{keys: wanted}(spread, bids, asks)

subscribe quote(id: str) -> f64

fn quotes(wanted: set<str>) -> dict<str, f64> => map(quote, wanted)

fn valued(id: str, size: f64) -> f64 => quote(id) * size

fn wanted_values(wanted: set<str>, sizes: dict<str, f64>) -> dict<str, f64> =>
    map(valued, wanted, sizes)

const fn or_zero(price: f64?) -> f64 {
    if price != null { return price }
    return 0.0
}

const fn spread_or_zero(bid: f64?, ask: f64?) -> f64 => or_zero(ask) - or_zero(bid)

fn every_spread(bids: dict<str, f64>, asks: dict<str, f64>) -> dict<str, f64> =>
    map{join: .outer}(spread_or_zero, bids, asks)

fn by_position(prices: list<f64>, factor: f64) -> list<f64> =>
    map(scaled, prices, factor)

fn three_scaled(prices: list<f64, 3>, factor: f64) -> list<f64, 3> =>
    map(scaled, prices, factor)

const fn take_second<B>(flag: bool, b: B) -> B => b

fn members(flags: list<bool, 2>, xs: list<i64, 2>) -> list<i64, 2> =>
    map(take_second, flags, xs)

fn copies(flags: list<bool, 2>, xs: list<i64, 2>) -> list<list<i64, 2>, 2> =>
    map(take_second, flags, xs)

fn total(prices: dict<str, f64>) -> f64 => reduce(add_, prices, -0.0)

struct Event { size: i64 }

const fn applied(position: i64, event: Event) -> i64 => position + event.size

fn position_after(events: list<Event>) -> i64 => reduce(applied, events, 0)
```

In `all_scaled`, `prices` is a `dict<str, f64>` for the parameter `price`,
an `f64`, so it is split, and `factor` is given whole: there is a child of
`scaled` for each key of `prices` (MAP-2, MAP-7). `members` and `copies`
illustrate MAP-2's proposed selection of a function given bare. For
`flags = [true, false]` and `xs = [3, 4]`, `members` splits both inputs
and publishes `[3, 4]`.
`copies` also splits `flags`. Splitting `xs` would give `take_second` an
`i64` result and contradict the requested list of lists, so `xs` is given
whole and `copies` publishes `[[3, 4], [3, 4]]` (MAP-2, MAP-3).
`all_labelled` gives
`labelled` nothing for `key`, which is each child's key (MAP-9). `spreads`
has a child for each key both dictionaries have (MAP-5), and
`wanted_spreads` one for each member of `wanted`, where a child whose key
`asks` has not sees `ask` as not valid (MAP-8). `quotes` splits a set: it
asks for a quote for each member of `wanted` while it is there (MAP-2,
MAP-5). `wanted_values` has a child for each member of `wanted` that is a
key of `sizes`, and gives it the member as `id` and the entry as `size`.
`every_spread` has a
child for each key either dictionary has; `spread_or_zero` takes each
`f64` as an `f64?`, so a child whose key `asks` has not runs with `ask`
null and publishes the negated bid (MAP-2, MAP-8). `by_position` is the form
by position, and gives a `list<f64>` (MAP-1); `three_scaled` has its
three children from the start, and gives a `list<f64, 3>` (MAP-7). `total` is the tree form:
`add_` declares `associative` and `commutative` for `f64`, and `-0.0` is its
identity (RED-3, RED-4, RED-6, RED-7). `position_after` is the ordered form:
`applied` takes an `i64` and an `Event`, so it folds the events in order
from 0 (RED-5).

Deliberate rejections: `map(scaled, factor: two, price: one)` with both
arguments an `f64`, which splits nothing (MAP-3); `map(spread, bids,
positions)` with `positions` a `list<f64>`, a dictionary and a list
(MAP-1); `map(valued, wanted, positions)`, a set and a list (MAP-1);
`map(valued, numbers, sizes)` with `numbers` a `set<i64>`, whose members
are no `str` (MAP-2, MAP-4); `map(basket, wanted)` with
`basket(ids: set<str>) -> f64`, which takes the set whole (MAP-2, MAP-3);
`map{keys: wanted}(scaled, items, factor)` with `items` a
`list<f64>`, since the form by position has no `keys`;
`map(scaled, quotes, factor)` with `quotes` a `dict<str, f64?>`, whose
members `scaled` would have to narrow (MAP-2);
`reduce(applied, events)`, the ordered form with no `zero` (RED-5); and
`reduce(spread, prices, 0.0)`, where `spread` is not known to be
associative and `prices` is a dictionary (RED-4). No execution is claimed.

Expected observation of MAP-2, MAP-5 and MAP-7: where `marked(id: str)` gives
`id + "!"`, and `wanted` is `{"a",}`, then `{"a", "b"}`, then `{"b",}`, the
call `map(marked, wanted)` publishes `{"a": "a!"}`, then `b` with `"b!"`
alone, and then takes `a` out. The child of `b` is one child in the last two
cycles, and does not run in the last.

Accepted illustration of MAP-11, a fragment:

```hgl
const fn doubled(prices: list<f64>) -> list<f64> => map(mul_, prices, 2.0)

const fn scaled(price: f64, factor: f64) -> f64 => price * factor

const fn halved(prices: dict<str, f64>) -> dict<str, f64> => map(scaled, prices, 0.5)

const fn length(id: str) -> i64 => len(id)

test in_value_code {
    assert doubled([1.0, 2.0]) == [2.0, 4.0]
    assert halved({"a": 3.0}) == {"a": 1.5}
    let left: list<i64> = [1, 2, 3]
    let right: list<i64> = [10, 20]
    assert map(add_, left, right) == [11, 22]       # the shorter (MAP-6)
    let wanted: set<str> = {"a", "bb"}
    assert map(length, wanted) == {"a": 1, "bb": 2}
}
```

`mul_` and `add_` are given bare, which rests on MAP-2's proposed selection.
`scaled`, whose types are written, does not.

Accepted illustration of RED-8, a fragment:

```hgl
const fn total(sizes: dict<str, i64>) -> i64 => reduce(add_, sizes, 0)

const fn appended(accumulated: i64, digit: i64) -> i64 => accumulated * 10 + digit

const fn number(digits: list<i64>) -> i64 => reduce(appended, digits, 0)

test reduced_in_value_code {
    assert total({"a": 1, "b": 2}) == 3
    assert total({:}) == 0
    assert number([4, 0, 2]) == 402                 # in order (RED-5)
}
```

Accepted illustration of MAP-2, MAP-5 and SET-2, complete module. Conformance
planned: no target writes a key by part yet
([hgl-compiler#3966](https://github.com/hhenson/hgl-compiler/issues/3966)).
Nothing declares `union` yet
([hgl_core#238](https://github.com/hhenson/hgl_core/issues/238)), so no
compiler accepts the whole module.

```hgl
module examples.keys_from_two_inputs

struct Option {
    id: str
    strike: f64
}

const fn strike_of(key: Option, first: f64?, second: f64?) -> f64 => key.strike

const fn rise(a: Option, b: Option) -> f64 => b.strike - a.strike

const fn strike_in(held: set<Option with key {.id}>, ask: bool) -> f64 {
    for what in held { return what.strike }
    return 0.0
}

fn strike_held(
    a: set<Option with key {.id}>, b: set<Option with key {.id}>, ask: bool
) -> f64 => strike_in(union(a, b), ask)

test the_first_argument_gives_the_key {
    let low = Option(id: "a", strike: 1.0)
    let high = Option(id: "a", strike: 2.0)
    let other = Option(id: "b", strike: 3.0)
    let mine: dict<Option with key {.id}, f64> = {low: 10.0}
    let theirs: dict<Option with key {.id}, f64> = {high: 20.0, other: 30.0}
    let from_mine: dict<Option with key {.id}, f64> = {low: 1.0, other: 3.0}
    let from_theirs: dict<Option with key {.id}, f64> = {high: 2.0, other: 3.0}
    assert map{join: .outer}(strike_of, mine, theirs) == from_mine
    assert map{join: .outer}(strike_of, theirs, mine) == from_theirs
    let before: set<Option with key {.id}> = {low,}
    let after: set<Option with key {.id}> = {high,}
    let risen: dict<Option with key {.id}, f64> = {low: 1.0}
    assert map(rise, before, after) == risen
    assert eval strike_held(
        a: [_, {high,}, _, {,}],
        b: [{low,}, _, {,}, _],
        ask: [true, true, true, true]
    ) == [1.0, 1.0, 1.0, 0.0]
}
```

`rise` is given the option that each set holds, not the child's key twice. In
the second cycle of `strike_held`, `a` takes the key that the union has from
`b`, and in the third `b` loses it. The union holds `low` until the fourth,
when neither has the key.
