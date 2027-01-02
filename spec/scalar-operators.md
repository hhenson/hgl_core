# Scalar operators and conversion

Status: OPS-12, OPS-13, OPS-14 and OPS-16 to OPS-18 are agreed, and OPS-15 and OPS-19 but
for their sentences that begin "Proposed:". `hgl/` does not declare the conversions that
OPS-19's second example table lists yet (hgl_core#1046). `hgl/` declares OPS-15's candidates for
tuples, and none for structs yet (hgl_core#753). It declares no
`convert<str>` for a struct yet (OPS-4, OPS-6, hgl-compiler#751). It declares
OPS-12's default candidates, OPS-14's collection and struct comparisons and
OPS-2's comparison of zoned datetimes. The pinned compiler rejects the
default comparison of a struct holding a list of itself (hgl_core#993).
Of OPS-18 `hgl/` takes two values of one concrete struct only where a field has
no `compare_`, a `T?` among them, and has no candidate for two values typed
as one abstract struct or for an `any` (hgl-compiler#5378). It rejects these
(`operator.no_candidate`), and a value that holds one as an element, a
position, a field, a dictionary's value or the payload of a `T?` or a
`result`; a set's member and a dictionary's key may be one. It sees a program's
`compare_` for a collection only where core has none for it: for a list or a
tuple with a part that has no `compare_`. Any other list or tuple, and a
dictionary, it takes part by part, and two sets that stand alone it compares by
their `==` where OPS-18 rejects them (hgl-compiler#5378).
The language's GEN-43 to GEN-47 came with commit dd17fe1c1702 of hgl_spec.
Agreed operator
domains for the scalar types other than numbers, the rounding and range
of a duration or an instant result, the comparison outcome type, the
domains of the conversion operator, what each conversion yields, its
options, and generic temporal identity handling. No native ABI is
specified. Run `python3 -B scripts/check_conformance.py --map -` from the
repository root to list each rule's cases. The sentences of OPS-2, OPS-7,
OPS-9, OPS-12 and OPS-14 that begin "Proposed:" are
proposed: OPS-2 admits, and `hgl/` declares, the comparison of two
`civil_datetime` values; which of the two is below is proposed. `hgl/` does
not take a struct or a tuple part by part under `.identity` yet (OPS-9,
hgl_core#747). It rejects a tuple that OPS-15 takes part by part without the
option (`operator.no_candidate`). Of any other it asks the type's own `add_`, or
`sub_` and `neg_`, two typed as one abstract struct among them, and it leaves
out a struct, a tuple or a fixed-size list that cannot be read whole. A literal
beside a null operand still fails (hgl_core#773).

## Contract

The [numeric contract](numeric-operators.md) covers `i64` and `f64`. This
chapter covers the other scalar types. The
[language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/expressions-and-bindings.md)
owns symbol syntax, precedence, and phase checking. An instant is a
`datetime`, `date`, `civil_datetime`, or `zoned_datetime`.

- **OPS-1.** The symbol operators admit the operand types of the first table
  below, beside those of the numeric contract and of the
  [tenor contract](tenor-operations.md), two collections, or one and an
  entry ([collection operations](collection-operations.md), COLL-8, COLL-9),
  the structs and tuples of OPS-15, and those a candidate a program
  declares takes. Of the comparisons a program declares `<=>` alone, and
  has the others from it (OPS-12). Every other
  pairing is a source rejection, `operator.no_candidate`. An operation that commutes admits
  its operands in either order; one that does not admits the order shown. A
  division of a duration takes `zero` as NUM-12 says. A `str` and an `i64`
  give the text repeated that many times, the empty text for a count of
  zero; a count below zero is an HGL error with code
  `numeric.out_of_range`. With `+`, two `bytes` give the octets of the left,
  then those of the right. None is checked or changed, so two parts of one
  UTF-8 character join to that character.
- **OPS-2.** `<`, `<=`, `>`, `>=`, and `<=>` compare two values of one type
  among `str`, `bytes`, `bool`, `date`, `time`, `datetime`,
  `civil_datetime`, and `duration`. Text is ordered by code point, so
  `"B" < "a"`, and `bytes` by unsigned octet (the language's TYPE-1), as
  text is. `false` is below `true`. An earlier `date`, `time`, or
  `datetime` is below a later one. A `duration` is ordered by its signed
  length, so `-5m < 0s`. Proposed: an earlier `civil_datetime` is below a
  later one. `==` and `!=` compare two values of one type, and two lists of one
  element type that OPS-14 compares, whatever the size of each. The zoned types
  have no order. Two `zoned_datetime` values are equal when their instants
  and their zone names both are; compared as UTC, they are equal when their
  instants are (the language's TYPE-2). The option is `utc`, a `bool`
  that is false unless given, `a =={utc: true} b`, declared by the
  candidates of `eq_` and `ne_` for two zoned datetimes. They have a
  `compare_` that says its type has no order (OPS-12): `equivalent` where
  `==` with no option is true, and `unordered` where it is not. Proposed: it takes `utc`
  too: `a <=>{utc: true} b` is `equivalent` where `a =={utc: true} b` is
  true, and `unordered` where that is false.
  A `tenor`'s order is its own (TEN-3). Numbers compare as the numeric
  contract says, an `i64` with an `f64` included.
  A struct, a list, a tuple, a dictionary, and a set follow OPS-12 as
  every type does: the candidate of `compare_` for the type, core's
  (OPS-14) or a program's, gives its `==`. Where there is none, `==` is
  structural, as follows. Two structs
  are equal when they are of one struct with the same generic arguments
  (the language's TYPE-3), and each field is equal. Two values typed as
  one abstract struct have core's `compare_` (OPS-14), and `==` is its
  outcome: false for two of different structs, or of one generic struct
  with different arguments. A more specific `compare_` a program
  declares for the parent gives its own.
  Two lists, and two
  tuples, are equal when they are of one length and each position is
  equal; two dictionaries when they have the same keys and each value is
  equal; two sets when they have the same members. A field, a position,
  and a value is equal as `==` of its own type has it, at every depth: by
  the `compare_` selected for that type, and by this structural `==` again
  where it has none. NUM-5 holds inside a value wherever the comparison
  reaches it:
  a struct, a list, a tuple, or a dictionary that holds a NaN is then not
  equal to itself. A part's own `compare_` may not examine the NaN.
  Where a graph gives `==` or `!=` a connection, the lifted call admits
  its operands as the language's FN-11 says. An operand that cannot be
  null needs a valid connection. One taken as a nullable type is null
  while its connection is not valid, so `p == null` is true once `p`
  loses its value (LIFT-5). A struct, a tuple or a fixed-size list that
  is valid and not all valid holds the call back (LIFT-11).
- **OPS-3.** `CmpResult` is the enum of comparison outcomes, with the members
  `less`, `equivalent`, `greater`, and `unordered`. `<=>` returns one
  (NUM-6). Of core's own candidates, only a numeric comparison, a tenor's
  (TEN-3), that of two zoned datetimes (OPS-2), and one of OPS-14's yield
  `unordered`; a candidate a program declares may. The
  other comparison forms return a bool.
- **OPS-4.** `convert<T>(value)` converts a value to the type T. Core
  supplies the conversions of the second table below. A program can
  declare candidates for types it owns (hgl_spec#708, GEN-4, GEN-5). A
  call with no matching candidate rejects. An integer literal fits an expected `f64`, but an
  `i64` binding needs conversion there (EXPR-5). Contextual typing,
  widening and reading an argument as its parameter requires are
  distinct from conversion (GEN-5d).
- **OPS-5.** Core's candidates of `&&`, `||`, and `!` take bools. A number
  or a string has no truth value. Three or more operands joined by `&&` alone with no
  intervening parentheses call `all_`, and those joined by `||` alone
  call `any_`. Core's candidates apply `and_` or `or_` from left to right.
  In value and runtime code a symbol short-circuits, a chain as well as
  a single link. A call by name evaluates every argument in written
  order (EXPR-2, EXPR-6, EXPR-20). A link that carries a configuration
  is a call of its own: it joins no chain, and evaluates both its
  operands (EXPR-20). Its operands are bools too (EXPR-6), so only core
  can give a link an option (EXPR-20, hgl_spec#708). Core's Boolean
  candidates have none.
- **OPS-6.** Core's conversions yield what the third table below says.
  The text of a number is all of the text: nothing stands before or
  after it, a space among them. The text a number converts to converts back
  to that number, a NaN to a NaN. What `convert<bytes>` gives converts back
  to the same number under the same `order` and `signed`. `bytes` to `i64`
  reads raw octets, not decimal digits, and accepts any length from 1 to 8
  octets without failing on fewer than expected; the caller checks the
  length first.
- **OPS-7.** A conversion is configured as division is (NUM-3, NUM-9).
  Options select how an `f64` is rounded to an `i64` and what a NaN becomes,
  an error or a sentinel value. A conversion can fail: an `f64` that is NaN,
  an infinity, or outside `i64` once rounded; text that is not what the
  third table reads as the type asked for; bytes that are not well-formed
  UTF-8; bytes converted to `i64` with no octets, more than 8 octets, or 8
  unsigned octets holding more than an `i64` does; an `i64` converted to
  `bytes` with a `size` outside 1 to 8, a number too large for `size`, or
  one below zero without `signed`. The message of a failed conversion
  between an `i64` and `bytes` says which of these it is, with what is at
  fault: the count of the octets, the `size`, or the number. Proposed: an
  `i64` that is no member's number fails its conversion to an enum. Proposed:
  an `i64` fails its conversion to a `datetime` as OPS-19 says. A conversion's
  error policy is checked wherever it can be: the conversion then returns
  `result<T, error>`, and a failure is an Err, ordinary result data
  (NUM-10). A policy under which a failure escapes instead is an option.
- **OPS-8.** The options of a conversion are those of the fourth table below.
  Each is declared by the conversions that use it. `rounding` is a
  `Rounding`, `order` a `ByteOrder`, and `invalid` an `InvalidPolicy`, each
  an enum of the members shown. `invalid` determines the result type and is
  resolved during source checking, as NUM-9 does for division: it is a
  generic value parameter of those conversions, and a call gives it a
  compile-time constant, in parentheses or in braces. `rounding` and `nan`
  are ordinary named parameters. In composition a connection given to
  either is an input of the lifted call. A tick of that input can publish a
  new result with the retained value. While the input is invalid its default
  applies (FN-6, FN-11). `size`, `order`, and `signed` are configuration
  parameters (FN-18): they are written in braces only, never in parentheses
  (`argument.unknown`), and never given a connection
  (`connection.as_constant`). `size` has no default, so
  `convert<bytes>(258)` rejects with `operator.no_candidate`. Proposed:
  `unit`, of an `i64` to a `datetime`, is a configuration parameter with no
  default too (OPS-19). A conversion that cannot fail returns T.
- **OPS-9.** Same-type temporal addition and subtraction may select an
  `invalid: .identity`, a const generic `InvalidInputPolicy` whose member is
  `identity`. Addition requires a value `add_(T, T) -> T`;
  subtraction requires value `sub_(T, T) -> T` and `neg_(T) -> T`. Core's
  candidates ask these of an operand that they take whole.
  The option admits no mixed operand or result types. It adds no scalar
  native entry points. Omission keeps ordinary candidate selection and
  lifting and validity admission. These temporal candidates require the
  explicit `.identity` option.
  Under `.identity`, use the table below of operands with a value. Input
  invalidation activates the node as END-4 specifies; silence retains input
  values and creates no work. Valid zero, empty text, and NaN remain values,
  not invalid inputs. Proposed: a literal on the right takes the left
  operand's type, as `[1]` does beside a `list<f64>` or an
  `atomic<list<f64>>`.

  **Null.** Under `.identity` a null is no value, as a whole operand and as a
  part of a struct or a tuple. It gives way to the other side. Where neither
  side has a value and one of them is null, the result is null. The table below
  of nulls shows this for two operands, or two fields, of type `i64?`. So the
  operation asked for is that of `i64`, and it is never given the null. A
  null inside a list or a dictionary is part of that collection, which is
  added whole. Without the option, a null part gives null (OPS-15). In value
  code a null whole operand is then read as an `i64` and fails with
  `value.null`. In a graph a connection of `i64?` is not read as one of `i64`
  (the language's ERR-12), and the call rejects (`operator.no_candidate`). For a
  program-owned type `Quote`, an eligible plain `+` taking two `Quote?`
  operands can be selected in value code and in a graph.

  **A type with its own operator.** `a +{invalid: .identity} b` is matched to
  a declaration like any other call. If the type declares a `+` that takes the
  `invalid` option, that one is used, and it decides the result: the table
  below of operands with a value and the rules for parts are core's. A node
  decides what a missing operand or part gives. A value function is lifted, and
  is not called while an operand it needs is missing or is not whole (the
  language's FN-11 and FN-12). If the type declares only a plain `+`, or none,
  core's is used.

  **Structs and tuples.** Core's takes a concrete struct and a tuple part by
  part, to any depth. It adds each part with that part's own
  `+{invalid: .identity}`, and never the struct as a whole. So an operand with
  a part that has no value is valid while another part of it has one (the
  language's TIME-9). One that loses its last part is not valid, and the result
  is what the other operand alone gives.

  The two operands are looked at as wholes first. Where each is null or not
  valid, the result is null if either is null, and otherwise is not valid.
  Where one is valid and not null, each part of the result is what the `+` for
  that part gives. The parts of an operand that is null as a whole are not
  valid, and are not null. The table below of two `Pair?` operands shows this.

  Where the `+` for a part is core's, a part that one operand alone has is that
  one's, negated where it is the right of a difference. A part that neither has
  is null in the result where either is null, and otherwise is not valid there.

  To have a struct added as a whole, use `atomic<T>`: it has no parts, so it
  is there or it is not, and two that are there are given to the plain `+` of
  `T`. Say `Position` has the fields `symbol: str` and `qty: i64`, and its
  plain `+` keeps the symbol. The table below of two `Position` values adds
  ("AAPL", 10) and ("AAPL", 5).

  **A part that has no such operator.** Core's `+` for a struct or a tuple
  needs a `+{invalid: .identity}` for every part: core's, which asks the plain
  `+` of the part's type, or one that the program declares for that type. A
  struct `Flagged` with a `bool` field has neither for that field, so the call
  rejects (`operator.no_candidate`), even where `Flagged` declares a plain `+`.
  The program can declare a `+` for `Flagged` that takes the option, or use
  `atomic<Flagged>`. With a configured `+` for `Flagged`, a struct with a
  `Flagged` field can also be added without a plain `+` for `Flagged`.

  The same holds for `-`. Core's asks the plain `-` and the unary `-` of the
  part's type.

  Proposed: two operands typed as one abstract struct have no candidate of
  core's, as in OPS-15. Two different concrete structs can arrive, and their sum
  would be of neither type. The program declares a `+` for the abstract struct
  that takes the option, or uses an `atomic` of it.

  **Lists, sets and dictionaries.** Each is an operand of the table whole, and
  so is a part that is one: two that are valid give what the type's own
  operation gives. A growing list with a gap is valid while a position of it
  has a value, and is read whole as the language's TIME-1 has it, so a
  `list<i64>` with one fails with `value.unset_read`. One that shrinks until
  only gaps are left is not valid: it is not read, and the result is what the
  other operand alone gives.
  Proposed: a fixed-size list is added whole, with the `+` the program
  declares for it, and the result waits while either list is valid and not
  `all_valid` (the language's TIME-9). A position of a `list<i64?, 2>` that has
  no value does not hold it back.
- **OPS-10.** A `duration` result is the exact result rounded to the nearest
  duration the type holds, a tie to the even one. The type's resolution is
  the language's (TYPE-2): a microsecond. A `duration` or an instant result
  outside its type's range is an HGL error with code `numeric.out_of_range`,
  as an `i64` result is (NUM-2): it neither wraps nor saturates. So is a
  `duration` multiplied or divided by a NaN or an infinity. A `date` with a
  `duration` added or taken away is the `civil_datetime` that far from the
  start of the date, whatever the duration. A `zoned_datetime` with a
  `duration` added or taken away is the instant that far away, in the same
  zone: its wall clock and offset are the zone's at that instant (the
  language's TYPE-2).
- **OPS-11.** `join` takes a `list<str>` in list order or a positional pack
  of strings in argument order (FN-8). It inserts `separator` between
  consecutive strings. The separator is a configuration parameter (FN-18)
  that defaults to one space. A connection given as the separator rejects
  (`connection.as_constant`, EXPR-14). With zero strings, the result is
  empty text. One string gives that string. When an input ticks, a lifted
  call publishes if every input is admitted and read successfully (FN-6,
  FN-11, FN-12). Each input needs `valid`. A fixed list waits for
  `all_valid`. A valid unsized `list<str>` with a gap is admitted, but
  reading it whole fails with `value.unset_read` (END-8, TIME-1).
- **OPS-12.** `<=>` gives a type its order and its equality, and is the one
  comparison a program implements. Only core declares candidates of `eq_`,
  `ne_`, `lt_`, `le_`, `gt_`, and `ge_`; one declared anywhere else is
  rejected where it is declared (the language's GEN-43). A library or project
  other than core declares a candidate of `compare_` only where at least one
  of the two types is its own: its `Account` with an `i64`, and not an `i64`
  with a `str`. All six are called,
  by sign and by name, given as function values, and named in a `requires`
  as any operator is.

  The six follow the outcome of `compare_`. Where it has a candidate for two
  types, core's default candidates for them read that outcome, as the
  numeric contract's table has it (NUM-6): `==` is true for `equivalent`,
  `<` for `less`, `<=` for `less` or `equivalent`, `>` for `greater`, and
  `>=` for `greater` or `equivalent`. `unordered` makes all five false.
  `ne_` is the complement of `eq_` wherever `eq_` has a candidate:
  `a != b` is `!(a == b)`. So a type declares `compare_` alone to have all
  seven.

  A type without an order says so at its `compare_`, in the declaration (the
  language's GEN-44). Proposed, with the language's GEN-45: it is written
  `impl const fn compare_{ordered: false}(lhs: Account, rhs: Account) -> CmpResult`.
  The type then has `==`, `!=`, and `<=>`, and
  `<`, `<=`, `>`, and `>=` have no candidate for it. This is read from the
  declaration, never from the body: a type whose `compare_` gives
  `unordered` for some values, or for all, has the four unless its
  declaration says otherwise. A `requires` asks for an order with
  `lt_(T, T) -> bool`.

  Each default delegates to a value candidate, as a requirement asks
  (the language's GEN-16): of `compare_` here, and of `eq_` for `ne_`.
  That is the candidate this rule means throughout. A graph has the
  defaults by lifting (FN-6), so a temporal candidate alone gives none.
  No `compare_` says which members of a set, or keys of a dictionary, are
  one (COLL-11).

  Core may declare a direct candidate of any of the six beside its default,
  such as an `==` that stops at the first field that differs. It gives in
  every case what the outcome of `compare_` gives, but where an option says
  otherwise: a tolerance (NUM-4), which does not configure `<=>` (NUM-7), and
  `utc` (OPS-2). Core declares four kinds of `eq_` beside the default:
  - For two numbers. With no tolerance it is true where `<=>` is
    `equivalent`. With `abs` or `rel` it is NUM-4's closeness, which `<=>`
    does not show: `1.0 =={abs: 0.01} 1.005` is true, and `1.0 <=> 1.005` is
    `less`.
  - For two zoned datetimes. With `utc` false it is true where `<=>`
    is `equivalent`. With `utc: true` it compares the instants alone (OPS-2).
  - For two values of one type that has no candidate of `compare_`: OPS-2's
    structural `==`.
  - For two values that hold others, where `abs` or `rel` is given (OPS-18).
    It is no candidate of a call with neither.

  Core's `ne_` carries the options core's `eq_` declares, `abs`, `rel`, and
  `utc`, and the six have no other. Proposed: an option that a program's
  `compare_` declares configures `<=>` alone, and the six read the outcome
  with that option at its default. A provider supplies `compare_` for the
  ordered types OPS-2 names and the first three kinds of `eq_` above. The
  defaults and the `compare_` for two zoned datetimes are HGL. The latter calls
  `eq_` for those datetimes.

  Accepted illustration, a fragment; conformance planned:

  ```hgl
  struct Grade {
      label: str
      rank: i64?
  }

  impl const fn compare_(lhs: Grade, rhs: Grade) -> CmpResult {
      if lhs.rank == null || rhs.rank == null { return .unordered }
      return lhs.rank <=> rhs.rank
  }

  test declared_order {
      let pass = Grade(label: "pass", rank: 1)
      let merit = Grade(label: "merit", rank: 1)
      let absent = Grade(label: "absent", rank: null)
      assert pass == merit && !(pass != merit)     # the outcome, not the fields
      assert pass <= merit && !(pass < merit)
      assert !(absent == absent) && absent != absent
      assert !(absent < pass) && !(absent >= pass)
  }
  ```
- **OPS-13.** `a % b` of two durations is the duration left by the floor
  of their quotient, which rounds toward negative infinity as `//` of two
  durations does: `a - q * b`, for that whole number q. Where the
  remainder is not zero it has the divisor's sign. It is defined by the
  exact quotient and not by `a // b` as an `i64`: the least duration
  `% -1us` is `0us`, though `//` of the two is out of range (NUM-2). It
  takes `zero` as `//` of two durations does (NUM-12): `.fail`, the
  default, or `.error`.
- **OPS-14.** Core declares `compare_` for two lists of one element type,
  whatever the size of each (the language's TYPE-10), and for two values
  of one tuple type, of one concrete struct, of one set type, and of one
  dictionary type, as the table of collection outcomes below says. A
  concrete struct is compared field by field where it has no `compare_` of
  its own. Each
  is a value candidate, and asks of the parts only the operator the
  table names, as a requirement (the language's GEN-16). So core
  declares none for a list, a tuple, or a concrete struct with a part
  that has no value candidate of `compare_`, an enum among
  them: unless a program declares one, it has OPS-2's `==` and no order.
  Core declares one for every set, and for every dictionary whose values
  have `==`.

  A missing order passes on. A list, a tuple, or a concrete struct with a
  part whose type has a `compare_` and no order (OPS-12), a
  `zoned_datetime` among them, has `==`, `!=`, and `<=>`, and none of `<`,
  `<=`, `>`, and `>=`. Core's candidate says so in its declaration: its
  order rests on `lt_` of each part, and its `compare_` does not (the
  language's GEN-45). Proposed: a struct that holds a list of itself so has
  an order where its other fields have one (the language's GEN-47).
  A set and a dictionary are ordered by size first and ask no part for an
  order: a `set<zoned_datetime>` has `<`.

  Core declares one too for two values typed as one abstract
  struct (the language's TYPE-3). It asks nothing of the fields, has an
  order, and
  compares at run time. Two values of different concrete structs, or of
  one generic struct with different arguments, are `unordered`. Two of
  one concrete struct compare field by field as the table has that
  struct, whatever candidate of `compare_` the struct itself
  has; a field whose type has no value candidate of `compare_` counts by
  its `==`, as `equivalent` where the two are equal and `unordered` where
  they are not. Core gives the concrete structs no order among
  themselves. So a part whose type is an abstract struct meets the
  requirement of the list, the tuple, or the concrete struct that holds
  it, and has an order there; every other part still has to meet its own.
  Core's candidate for
  the parent is not one for two values typed as one concrete struct: of
  core's they have that struct's `compare_`, or none. A candidate a
  program declares for the parent is selected for them as for any
  arguments (the language's TYPE-3 and GEN-5).

  The other comparisons follow by OPS-12, and `==` is the outcome: a
  position and a field count
  by their `<=>`, a dictionary's value by its `==`. A list is not ordered
  as text is: length decides first, a fixed size included. Two sets, and
  two dictionaries, of one size that are not equal are `unordered`; a
  subset is not looked for. A NaN the comparison reaches makes it
  `unordered` (NUM-5), and one in a longer or shorter list is not
  reached. A candidate of `compare_` a program declares is selected where it
  is the more specific, and one as specific as core's is ambiguous with it
  (the language's GEN-5). In a graph the result is that of the lifted value
  candidate (FN-6), in each cycle and for each tick, whatever temporal
  candidate core declares for a collection's temporal form.
- **OPS-15.** `+`, `-`, `*`, `/`, `//` and `%` of two values of one concrete
  struct, or of one tuple type, give a value of that type. Each field, or
  position, is what the operator gives for that part of the two. Unary `-`
  gives each part negated. With one other value on either side, `price * 2.0`
  or `2.0 * price`, each part takes that value. A part that is itself a struct
  or a tuple is taken the same way, and one that is a list, a set or a
  dictionary as COLL-8 and COLL-9 say: a list field is joined by `+`.
  Core declares these as value candidates, each of which requires of every
  part a value candidate of the operator that gives the part's own type (the
  language's GEN-16). Of a part of type `T?` each requires the operator of `T`,
  since a requirement reads no `T?` as its `T` (GEN-16c). So `/` rejects for a
  struct with an `i64` field, as it gives an `f64`, and `*` rejects for one with
  a list field (`operator.no_candidate`). A program can supply a candidate
  for the part if it owns a type in the candidate's signature. For a part
  of type `T?`, core asks for the operation on `T`. For core-only part
  types, a program can supply a candidate for the whole struct it declares.
  An eligible, more specific candidate for the whole type is selected
  (the language's GEN-5).
  A part of type `T?` that is null in either operand is null in the result, and
  unary `-` of a null part is null. The operator of `T` is never given the null,
  and the program need declare none for `T?`. Proposed: one that it does declare
  for `T?` is not called. In a graph the call is lifted, and waits until each
  operand is whole (the language's FN-12). OPS-9 says what a null part, and one
  with no value, give under `invalid: .identity`. The comparisons are OPS-12's
  and OPS-14's, not this rule's. Proposed: core's candidates declare no option,
  and each part takes its operator's defaults. Proposed: `tuple<>`, and a struct
  with no field, have no part to take another value, and so no candidate of
  core's with one. Proposed: two values typed as one
  abstract struct have no candidate of core's.
- **OPS-16.** `contiguous(data)` gives the octets of a `bytes` in one block
  (the language's TYPE-24). The result equals `data`. Where `data` is one
  block already nothing is copied, and else the octets are, once.
- **OPS-17.** `convert<rolling_window<V, Max, Min>>(value)` gives a window
  (the language's TYPE-11) of what a connection publishes. `value` is a
  connection of V or of `atomic<V>`, and V any type a window holds. The
  sizes are tick counts or durations, and a minimum left out is the
  maximum.
  1. Each tick of `value` that leaves it with a whole V is one arrival, in
     that cycle, of the whole V: an equal value arrives again, and a change
     of one entry brings the whole dictionary. A V is whole where
     `ok(value)` makes it a success (the language's ERR-15). A `Quote`
     whose `ask` has no value yet is not: nothing arrives, and nothing
     fails. With an `ask` of `f64?` it is, and arrives with a null there. A
     `list<i64>` with a position that has no value is not whole either.
  2. A null of a `V?` and a NaN arrive as any value does. They are held, and
     count towards the minimum and the maximum.
  3. V is the type published, and nothing is converted: an `i64` gives no
     window of `f64`, an `f64?` or a `result<f64, error>` none of `f64`, and
     a window none of another size (`operator.no_candidate`).
     `convert<f64>(count)`, `not_null(price)` or `ok_value(outcome)` stands
     inside the call.
  4. The window ticks and is valid as END-9 says: valid from the first
     arrival, all valid from the minimum, and one of a duration ticks as a
     value leaves it too. A value function given the window waits for the
     minimum (the language's FN-11). It is not called for a window that is
     empty again, and keeps its last result.
  5. Where `value` loses its value nothing arrives. The window keeps what
     it holds, and in one of a duration each value still leaves by its age.
  6. The window is empty where the call starts. In a branch or a mapped
     child, the value that `value` holds at that start is the first
     arrival, with the time of the start.
  7. The candidates are temporal: a call in value code rejects
     (`call.role`), and one in a hook or a value function finds none
     (`operator.no_candidate`).
- **OPS-18.** `==` and `!=` take the tolerances `abs` and `rel` (NUM-4, NUM-11)
  also for two values that hold others: two lists of one element type, whatever
  the size of each, and two values of one tuple, set, dictionary or struct
  type, an abstract struct among them, of one `T?`, or of one `result` type. Two
  numbers that stand in the same place of the two, at any depth, are compared as
  NUM-4 and NUM-5 say, each pair with the same tolerances. Nothing else changes:
  1. The shape is exact: the length of a list, the keys of a dictionary, the
     type of a struct, which side of a `result` is held, and where a null
     stands. A null is within no tolerance of a number.
  2. A member of a set and a key of a dictionary are found by identity
     (COLL-11, NUM-7), so a number there has no tolerance: `{1, 2}` and
     `{1, 3}` differ under any.
  3. A part that is no number and holds none, a text, a date or an enum,
     compares by the `==` of its type. So a value with no number inside takes
     the options and compares exactly. A text, a date or another such value
     that stands alone takes none (`operator.no_candidate`).
  4. A program gives its type a comparison with `compare_` alone (the
     language's GEN-43), and a tolerance does not configure `<=>` (NUM-7). So
     two values of a type whose `==` is a program's `compare_` take no
     tolerance (`operator.no_candidate`), except two sets that stand alone,
     and as a part of another value they compare by that `==`, which is given
     none. Two sets that stand alone take the options all the same, and
     compare by their `==`, the program's included, which is given none: by
     item 2 no member has a tolerance. Two values of a `result` or a `T?` type
     whose `==` is a program's `compare_`, standing alone and not connections,
     are then read, as any operand is that no candidate takes whole (the
     language's ERR-12 and ERR-15): where the type they hold takes a tolerance,
     what they hold is compared. A failure is raised, and a null fails with
     `value.null`.
  5. A tolerance that NUM-4 refuses fails with `numeric.invalid_tolerance`
     also where no two numbers are compared, as for two empty lists.
  6. `!=` is the complement of `==` with the same options. A call with neither
     option is OPS-12's.
  7. Under tolerances that NUM-4 takes, a failure passes on from the read in
     item 4, and from every `==` that the comparison calls, for a part (items 3
     and 4) or for two sets that stand alone (item 4). Each is the program's
     `compare_` where it gives one, and what that raises is raised here. A part
     that is an Err or a null is not read, and so is not raised for what it is:
     it is compared by item 1 or, where its type has a `compare_` of the
     program's, given to that, which can itself fail. The positions of a list
     or a tuple and the fields of a struct are compared in order, and none
     after the first that differs, so a `compare_` past that one is not called
     and cannot fail the comparison.

- **OPS-19.** Dates and times convert to and from text, and to one another.
  1. **Written.** `convert<str>` of a `date`, a `time`, a `datetime`, a
     `civil_datetime` or a `duration` gives the text of FMT-5.
  2. **Read.** Text is read as the literal of the type asked for, without its
     `@` (the language's LEX-11 to LEX-13, LEX-19), and a `duration` after one
     optional `-`. It is all of the text. Text that is no such literal fails
     (OPS-7), as does one whose instant is outside the years 1 to 9999 in UTC.
     One form is read that no literal has: a `zoned_datetime`'s offset with
     seconds that are not zero, `-04:56:02`, as its text gives one (the
     language's TYPE-2). It is checked against the zone as any written offset
     is. So what `convert<str>` writes reads back as the same value, for every
     type here.
  3. **An offset decides** where the text names no zone. A date and time with an
     offset is then a `datetime`, one with none a `civil_datetime`. Each fails to
     read as the other: text with no offset names no instant, and no offset is
     assumed. A date and time with a zone name is a `zoned_datetime`, with an
     offset or without one (the language's LEX-11), and fails to read as either.
  4. **A zone** is given by the call and is never the machine's. A conversion
     that needs one and is given none has no candidate. One from a `datetime`
     with no zone reads it in UTC, and one from a `zoned_datetime` reads it on
     its own clock (IDX-8).
  5. **A local time in a zone** is taken as LEX-12 takes a literal with no
     offset: the first of two, and one that the clocks skip moves on by the
     length of the gap.
  6. Proposed: the zone is an ordinary parameter, `zone: timezone`, and so can be
     a connection.
  7. Proposed: an `i64` is a count of `unit`, a `duration`, from the start of
     1970 in UTC: `convert<datetime>{unit: 1ms}(count)`. Proposed: `unit` has no
     default, since systems count in seconds, milliseconds and microseconds
     alike. Proposed: the conversion fails for a `unit` that is not above zero,
     and for an instant outside the years 1 to 9999.

| Operator | Operands | Result |
| --- | --- | --- |
| `+` | `str` and `str` | `str` |
| `+` | `bytes` and `bytes` | `bytes` |
| `+` | `duration` and `duration` | `duration` |
| `+` | A `datetime`, `civil_datetime`, or `zoned_datetime` and a `duration`, in either order | That instant's type |
| `+` | `date` and `duration`, in either order | `civil_datetime` |
| `+` | `date` and `time`, in either order | `civil_datetime` |
| `-` | `duration` less `duration` | `duration` |
| `-` | A `datetime`, `civil_datetime`, or `zoned_datetime` less a `duration` | That instant's type |
| `-` | `date` less a `duration` | `civil_datetime` |
| `-` | `datetime` less `datetime`, `date` less `date`, `civil_datetime` less `civil_datetime` | `duration` |
| `*` | `duration` and `i64` or `f64`, in either order | `duration` |
| `*` | `str` and `i64`, in either order | `str` |
| `/` | `duration` by `i64` or `f64` | `duration` |
| `/` | `duration` by `duration` | `f64` |
| `//` | `duration` by `duration` | `i64` |
| `%` | `duration` by `duration` | `duration` |
| `-x` | `duration` | `duration` |
| `<`, `<=`, `>`, `>=` | Two of one ordered type (OPS-2), or two that OPS-14 orders | `bool` |
| `<=>` | Two of one ordered type (OPS-2), two `zoned_datetime`, or two that OPS-14 compares | `CmpResult` |
| `==`, `!=` | Two values of one type, or two lists that OPS-14 compares. With a tolerance, also two lists of one element type, whatever the size of each, that OPS-18 takes | `bool` |

| `convert` from | To |
| --- | --- |
| `i64` | `f64`, `bool`, `str`, `bytes`, an enum. Proposed: `datetime` (OPS-19) |
| `f64` | `i64`, `bool`, `str` |
| `bool` | `i64`, `f64`, `str` |
| `str` | `i64`, `f64`, `bool`, `bytes`, `date`, `datetime`, `civil_datetime`, `duration` |
| `bytes` | `str`, `i64` |
| `date` | `datetime`, `str` |
| `datetime` | `date`, `str` |
| `civil_datetime` | `date`, `str` |
| `zoned_datetime` | `date`, `civil_datetime` |
| `time`, `duration` | `str` |
| `tenor` | `str` |
| `Type` | `str` |
| `requestor_id`, `request_id` | `str` |
| An enum | `i64`, `str` |
| A list, a set, a dictionary, a tuple, a struct | `str` |
| `list<A>` where struct `A` inherits from abstract struct `B` | `list<B>` |
| A connection of V or of `atomic<V>` | `rolling_window<V, Max, Min>` (OPS-17) |
| A list, set, dictionary or nonempty tuple delta | `str` |
| `delta<T?>` where `delta<T>` has text as a part of a collection, or `delta<atomic<T?>>` where `T` has it (FMT-5) | `str` |
| A nullable whose payload's type has `str` | `str` |
| `error` | `str` |
| A `result` whose value and error types have text | `str` |

| Conversion | Yields |
| --- | --- |
| `i64` to `f64` | The nearest `f64` |
| `i64` to `bytes` | The number in `size` octets, the highest first unless `order: .little`, and in two's complement where `signed: true` |
| `f64` to `i64` | The integer its rounding selects (OPS-7) |
| `i64` or `f64` to `bool` | False for zero, true otherwise; NaN is true |
| `bool` to `i64` or `f64` | 0 or 1 |
| `i64` to `str` | Its decimal digits, after a `-` where it is below zero: `42`, `-3` |
| `f64` to `str` | The shortest decimal text that reads back as the same `f64`, always with a `.` or an exponent, after a `-` where its sign is negative: `3.0`, `0.1`, `-2.5`, `-0.0`. It has an exponent where the number is 1e16 or more, or below 1e-4 and not zero, in size: `1e21`, `1.5e-7`. A NaN is `nan`, and the infinities are `inf` and `-inf` |
| `bool` to `str` | `true` or `false` |
| `str` to `i64` | The number the text writes: an integer literal, after one optional `-`: `"42"`, `"-3"`, `"0x1F"`, `"1_000"`. A number outside `i64` fails |
| `str` to `f64` | The `f64` nearest the number the text writes, a tie to the even one: a float or an integer literal, after one optional `-`: `"2.5"`, `"-1e5"`, `"3"`. One that rounds to an infinity fails, as its literal is rejected (the language's LEX-20). `"nan"` is a NaN, and `"inf"` and `"-inf"` are the infinities |
| `str` to `bool` | True for `"true"` and false for `"false"` |
| `str` to `bytes`, `bytes` to `str` | UTF-8 |
| `bytes` to `i64` | The number its octets hold, 1 to 8 of them, the highest first unless `order: .little`, and in two's complement where `signed: true` |
| `date` to `datetime` | The start of that date, in UTC |
| `datetime` to `date` | The date of the instant, in UTC |
| `civil_datetime` or `zoned_datetime` to `date` | The date on its own clock |
| `zoned_datetime` to `civil_datetime` | The date and time on its own clock |
| A `date`, `time`, `datetime`, `civil_datetime` or `duration` to `str` | Its text with no specifier (FMT-5): `2026-11-22`, `09:30:00`, `2026-11-22T09:30:00Z`, `2026-11-22T09:30:00`, `1h30m` |
| `str` to `date`, `datetime`, `civil_datetime` or `duration` | The value of the literal it writes, without an `@` (OPS-19): `"2026-11-22"`; `"2026-11-22T09:30Z"`, `"2026-11-22T09:30:00.25+01:00"`; `"2026-11-22T09:30"`; `"1h30m"`, `"-1.5s"` |
| `i64` to `datetime` | Proposed: the instant so many of `unit` after `@1970-01-01T00:00Z` (OPS-19) |
| `tenor` to `str` | Its text, in its largest units (TEN-9) |
| `list<A>` to `list<B>` | The same elements |
| A connection of V or of `atomic<V>` to `rolling_window<V, Max, Min>` | The window of the values published (OPS-17) |
| `Type` to `str` | Its canonical diagnostic spelling (TYPE-18, FMT-5) |
| `requestor_id` or `request_id` to `str` | The implementation's text: equal ids of one type give equal text, and unequal ids unequal text ([services](services.md), CSVC-23) |
| An enum to `str` | The member's name: `"buy"` for `Side.buy` (the language's TYPE-7) |
| An enum to `i64` | The member's number |
| `i64` to an enum | The member of that number |
| A list, a set, a dictionary, a tuple or a struct to `str` | The value as a program writes it, a `str` among its parts in quotes: `[1, 2]`, `{1, 2}`, `{"a": 1}`, `(1, "a")`, `Point(x: 1.0, y: 2.0)` ([formatting](formatting.md), FMT-5) |
| A list, set or dictionary delta to `str` | Its TYPE-16 constructor, omitting empty or null properties (FMT-5) |
| `delta<T?>` to `str` where `delta<T>` has text as a part of a collection, or `delta<atomic<T?>>` to `str` where `T` has it | Its TYPE-16 constructor, with no argument for a published null and `value` for a published value (FMT-5) |
| A nonempty tuple's delta to `str` | Its TYPE-16 constructor, omitting an all-null `updated` and an empty `removed` (FMT-5) |
| A nullable to `str` | The payload's text, or `null` where the value has none |
| `error` to `str` | Its constructor, a null `code` left out: `error(message: "bad")`, `error(message: "bad", code: "convert.invalid")` |
| A result to `str` | The value as a program writes it, taken whole, each side as a part is: `ok(3)`, `err(error(message: "bad"))` |

| Option | Applies to | Members | Default |
| --- | --- | --- | --- |
| `rounding` | `f64` to `i64` | `.truncate`, toward zero; `.floor`, toward negative infinity; `.ceiling`, toward positive infinity; `.half_even`, to the nearest, a tie to the even integer; `.half_up`, to the nearest, a tie away from zero; `.half_down`, to the nearest, a tie toward zero | `.truncate` |
| `nan` | `f64` to `i64` | An `i64?`: the value a NaN converts to. Null leaves a NaN to `invalid` | null |
| `size` | `i64` to `bytes` | An `i64` from 1 to 8, configuration parameter (in braces only) | None: `convert<bytes>(258)` rejects with `operator.no_candidate` |
| `unit` | Proposed: `i64` to `datetime` | Proposed: a `duration` above zero, configuration parameter (in braces only) | Proposed: none, and `convert<datetime>(count)` rejects with `operator.no_candidate` |
| `order` | `i64` to `bytes`, `bytes` to `i64` | `ByteOrder`, configuration parameter (in braces only): `.big`, most significant octet first; `.little`, least significant octet first | `.big` |
| `signed` | `i64` to `bytes`, `bytes` to `i64` | A `bool`, configuration parameter (in braces only): two's complement where true | `false` |
| `invalid` | Every conversion that can fail (OPS-7) | `.error`: the conversion returns `result<T, error>`, and a failure is an Err carrying error code `convert.invalid`. `.fail`: it returns T, and a failure is an escaping HGL error with that code | `.error` |

| `a <=> b` of two (OPS-14) | Asks of the parts | Outcome |
| --- | --- | --- |
| Lists of one element type | `compare_` of the element type; for an order, `lt_` too | `less` or `greater` where `a` is the shorter or the longer. Of one length, the outcome of the first position that is not `equivalent`, `unordered` included; `equivalent` where every position is, and for two empty lists |
| Tuples of one type | `compare_` of each position's type; for an order, `lt_` too | As two lists of one length |
| Values of one concrete struct | `compare_` of each field's type; for an order, `lt_` too | As two lists of one length, the fields in the order `convert<str>` writes them (FMT-5) |
| Values typed as one abstract struct | Nothing | `unordered` where the two are not of one concrete struct with the same generic arguments (the language's TYPE-3). Otherwise as two values of that concrete struct, save that a field whose type has no `compare_` is `equivalent` where it is `==` and `unordered` where it is not |
| Sets of one type | Nothing | `less` or `greater` where `a` has the fewer or the more members. Of one size, `equivalent` where they have the same members, and `unordered` otherwise |
| Dictionaries of one type | `eq_` of the value type | `less` or `greater` where `a` has the fewer or the more entries. Of one size, `equivalent` where they have the same keys and each value is `==`, and `unordered` otherwise |

| Operands with a value under `invalid: .identity` (OPS-9) | Addition | Subtraction |
| --- | --- | --- |
| Both | `add_(lhs, rhs)` | `sub_(lhs, rhs)` |
| Left only | `lhs` | `lhs` |
| Right only | `rhs` | `neg_(rhs)` |
| Neither | Null where either is null, otherwise invalidate the output | Null where either is null, otherwise invalidate the output |

| Nulls under `invalid: .identity` (OPS-9): left operand | Right operand | Addition | Subtraction |
| --- | --- | --- | --- |
| null | 5 | 5 | -5 |
| 5 | null | 5 | 5 |
| null | null | null | null |
| null | nothing yet | null | null |
| nothing yet | null | null | null |

| Two `Pair?` operands under `invalid: .identity` (OPS-9), a struct of `x: i64` and `y: i64`: left | Right | Addition |
| --- | --- | --- |
| null | nothing yet | null |
| null | `x` is 5, `y` has no value | `x` is 5, `y` is not valid |
| null | then not valid again | null |
| nothing yet | nothing yet | Invalidate the output |

| Two `Position` values (OPS-9) | `a + b` | `a +{invalid: .identity} b` |
| --- | --- | --- |
| `Position` | ("AAPL", 15) | ("AAPLAAPL", 15) |
| `Position`, which also declares a `+` with the option that keeps the symbol | ("AAPL", 15) | ("AAPL", 15) |
| `atomic<Position>` | ("AAPL", 15) | ("AAPL", 15) |

## Examples

The first call joins a list with a supplied separator. The second joins
positional strings with the default separator (OPS-11).

```hgl
join{separator: ", "}(["a", "b"])
join("a", "b", "c")
```

They give `"a, b"` and `"a b c"` respectively.

The [wired identity example](temporal-arithmetic.md) shows OPS-9 through
publication, invalidation, silence, and recovery.

Accepted expression fragments, with `count` an `i64` in scope:

```hgl
"a" + "b"
5m + 30s
@2026-09-03T09:30Z + 5m
5m + @2026-09-03T09:30Z
@2026-09-04 - @2026-09-03
2 * 5m
5m / 2m
5m <=> 30s
convert<f64>(count)
```

Their types are `str`, `duration`, `datetime`, `datetime`, `duration`,
`duration`, `f64`, `CmpResult`, and `f64`. Deliberate source rejections under
OPS-1: `5m - @2026-09-03T09:30Z`, a duration less an instant; `"a" + 1`;
`@2026-09-03 + @2026-09-04`. Under OPS-5: `1 && true`. Executable conformance
is planned.

A duration result rounds to the type's resolution, and one out of range is
an error (OPS-10):

| Expression | Result |
| --- | --- |
| `5m / 3` | `100s`, exactly |
| `1us * 0.5`; `3us * 0.5` | `0us`; `2us`: half a microsecond is a tie, and goes to the even one |
| `1us / 3`; `2us / 3` | `0us`; `1us` |
| A duration times an infinity or a NaN | HGL error with code `numeric.out_of_range` |
| `@9999-12-31T23:59:59Z + 1d` | HGL error with code `numeric.out_of_range` |

Text is repeated a count, in either order (OPS-1):

| Expression | Result |
| --- | --- |
| `"ab" * 2`; `2 * "ab"` | `"abab"` |
| `"ab" * 0` | `""` |
| `"ab" * -1` | HGL error with code `numeric.out_of_range` |

Two `bytes` are joined (OPS-1), with `ping` the `bytes` of `"PING"` and `none`
those of `""`:

| Expression | Result |
| --- | --- |
| `convert<bytes>("PI") + convert<bytes>("NG")` | `ping` |
| `ping + none`; `none + ping` | `ping` |
| `ping + "!"`; `ping * 2` | Rejects, `operator.no_candidate` |

A date and a duration give a civil datetime (OPS-1, OPS-10):

| Expression | Result |
| --- | --- |
| `@2026-09-03 + 2d`; `2d + @2026-09-03` | `@2026-09-05T00:00` |
| `@2026-09-03 + 36h` | `@2026-09-04T12:00` |
| `@2026-09-03 - 1h` | `@2026-09-02T23:00` |

A duration moves a zoned datetime's instant (OPS-10), and two zoned
datetimes are equal by instant and zone name (OPS-2). London's clocks go
forward an hour at 01:00 UTC on 29 March 2026:

| Expression | Result |
| --- | --- |
| `@2026-03-28T12:00+00:00[Europe/London] + 1d` | `@2026-03-29T13:00+01:00[Europe/London]`: 86,400 seconds later |
| `@2026-03-29T00:30+00:00[Europe/London] + 1h` | `@2026-03-29T02:30+01:00[Europe/London]` |
| `@2026-09-03T09:30+01:00[Europe/London] == @2026-09-03T08:30+00:00[UTC]` | false: one instant, two zones |
| `@2026-09-03T09:30+01:00[Europe/London] =={utc: true} @2026-09-03T08:30+00:00[UTC]` | true |

The [zoned datetime cases](https://github.com/hhenson/hgl_core/blob/main/tests/core_conformance/zoned_datetimes.hgl)
check these.

Accepted illustration of equality between values that hold others (OPS-2),
complete module:

```hgl
module examples.equality

struct Point {
    x: f64
    y: f64
}

abstract struct Shape {}

struct Tagged<T> : Shape {
    tag: T
}

const fn same(lhs: Shape, rhs: Shape) -> bool => lhs == rhs

test equality {
    assert Point(x: 1.0, y: 2.0) == Point(x: 1.0, y: 2.0)
    let odd = Point(x: 0.0 / 0.0, y: 0.0)
    assert odd != odd
    assert [odd.x] != [odd.x]
    assert !same(Tagged(tag: 1), Tagged(tag: 1.0))
}
```

`odd` holds a NaN, so it is not equal to itself, and neither is a list of
that NaN. A `Tagged<i64>` is no `Tagged<f64>`, so the two are `unordered`
(OPS-14), and not equal, where they meet as values of their parent.
Executable conformance is planned.

Accepted illustration of the order of values that hold others (OPS-14),
a fragment with `Point` as above. See the `collection_order` and
`struct_order` parts of `core_conformance`:

```hgl
test collection_order {
    assert [2] < [1, 1]                          # length first
    let short: list<i64, 1> = [9]
    let long: list<i64, 2> = [1, 1]
    assert short < long && short != long         # a fixed size too
    assert ([1, 3] <=> [2, 0]) == .less          # then the first difference
    let nan: f64 = 0.0 /{zero: .nan} 0.0
    assert ([1.0, nan] <=> [1.0, nan]) == .unordered
    assert ([nan] <=> [nan, 1.0]) == .less
    assert (1, "b") < (1, "c")
    assert Point(x: 1.0, y: 5.0) < Point(x: 2.0, y: 0.0)

    let one: set<i64> = {9,}
    let low: set<i64> = {1, 2}
    let high: set<i64> = {2, 3}
    assert one < low && one < high               # fewer members
    assert (low <=> high) == .unordered && low != high
    assert !(low < high) && !(low >= high)

    let few: dict<str, i64> = {"a": 9}
    let left: dict<str, i64> = {"a": 1, "b": 2}
    let right: dict<str, i64> = {"a": 1, "b": 3}
    assert few < left
    assert (left <=> right) == .unordered        # one size, a value differs
    assert (left <=> left) == .equivalent
}
```

Deliberate source rejection: `<` of two `list<zoned_datetime>`, whose
elements have no order. `==` and `<=>` of the two are accepted (OPS-14).
Proposed: the code is `operator.unordered` (the language's GEN-46).
Case `conformance.language.rejected::list_of_unordered_elements_has_no_order`.

Accepted illustration of the order of two values seen through an abstract
struct (OPS-14), a fragment. `order` is covered by
`core_conformance::values_typed_as_one_abstract_struct_compare_by_the_struct_each_holds`,
and `pair_below` by
`core_conformance::a_position_compares_by_the_order_of_its_type`:

```hgl
abstract struct Leg {}

struct Fixed : Leg {
    rate: f64
}

struct Timed : Leg {
    rank: i64
    at: zoned_datetime
}

const fn order(lhs: Leg, rhs: Leg) -> CmpResult => lhs <=> rhs

const fn pair_below(lhs: Leg, rhs: Leg) -> bool => (lhs, 1) < (rhs, 2)

test parent_order {
    let low = Fixed(rate: 1.0)
    let london = Timed(rank: 1, at: @2026-09-03T09:30+01:00[Europe/London])
    let utc = Timed(rank: 1, at: @2026-09-03T08:30+00:00[UTC])
    assert order(low, Fixed(rate: 2.0)) == .less         # one struct: its fields
    assert order(low, london) == .unordered              # two structs
    assert order(london, london) == .equivalent
    assert order(london, utc) == .unordered              # `at` has no order
    assert order(london, Timed(rank: 2, at: utc.at)) == .less  # `rank` first
    assert pair_below(low, low) && !pair_below(low, london)
}
```

Deliberate source rejection: `london < utc`, two values typed as `Timed`,
whose `at` has no order. Proposed: the code is `operator.unordered` (the
language's GEN-46).
Case `conformance.language.rejected::concrete_struct_with_an_unordered_field_has_no_order`.

Accepted expression fragments for OPS-8, with `price` an `f64` in scope:

```hgl
convert<i64>(price)
convert<i64>(price, rounding: .half_even)
convert<i64>(price, nan: 0)
convert<i64>(price, invalid: .fail)
convert<f64>("1.5")
```

Their types are `result<i64, error>` for the first three, `i64`, and
`result<f64, error>`. With `nan: 0` a NaN converts to 0; an infinity still
fails. Deliberate source rejection: `convert<i64>(price, invalid: policy)`
with `policy` no constant, which leaves the result type unresolved.

Accepted illustration, complete module (OPS-17):

```hgl
module examples.window_of_a_stream

struct Quote {
    bid: f64
    ask: f64
}

const fn mean(prices: list<f64>) -> f64 => (prices[0] + prices[1] + prices[2]) / 3.0

const fn count(prices: list<f64>) -> i64 => len(prices)

fn counted(quotes: rolling_window<Quote, 3, 1>) -> i64 {
    when { return len(quotes) }
}

fn smoothed(price: f64) -> f64 => mean(convert<rolling_window<f64, 3>>(price))

fn recent(price: f64) -> i64 => count(convert<rolling_window<f64, 3us, 0s>>(price))

fn quoted(bid: f64, ask: f64) -> i64 =>
    counted(convert<rolling_window<Quote, 3, 1>>(Quote(bid: bid, ask: ask)))

test window_of_a_stream {
    assert eval smoothed(price: [1.0, 2.0, 3.0, 7.0]) == [_, _, 2.0, 4.0]
    assert eval{length: 10us} recent(price: [1.0, 2.0]) == [1, 2, _, _, 1, _]
    assert eval quoted(bid: [1.0, _, 2.0], ask: [_, 3.0, _]) == [_, 1, 2]
}
```

`mean` waits for three prices. In `recent` the first price leaves at 4us,
one smallest step after its age is 3us, and `count` is called again. The
second leaves at 5us. The window is then empty, `count` is not called, and
1 stays. The first `Quote` arrives at 1us, when it has both prices.

A window of a duration written with no minimum, `rolling_window<f64, 5m>`,
is all valid only in a cycle in which its oldest value is exactly 5m older
than its newest. A minimum of `0s` asks for one value, and one of `4m` for
values that span four minutes.

An `i64` and its octets convert with configuration parameters in braces
(OPS-4, OPS-6 to OPS-8):

| Expression | Result |
| --- | --- |
| `convert<bytes>{size: 4, invalid: .fail}(258)` | The octets `0, 0, 1, 2` |
| `convert<bytes>{size: 4, order: .little, invalid: .fail}(258)` | The octets `2, 1, 0, 0` |
| `convert<i64>(convert<bytes>("\u{0}\u{0}\u{1}\u{2}"), invalid: .fail)` | `258` |
| `convert<i64>(convert<bytes>("42"), invalid: .fail)` | `13362`: octets, not digits |
| `convert<bytes>(258)` | Rejects, `operator.no_candidate` (`size` omitted) |
| `convert<i64>(data, order: .little)` | Rejects, `argument.unknown` (`order` in parentheses) |
| `convert<bytes>{size: width}(count)` with `width` a connection | Rejects, `connection.as_constant` |

Text and times (OPS-19), with each conversion that can fail under `invalid: .fail`:

| Expression | Result |
| --- | --- |
| `convert<datetime>("2026-09-03T09:30+01:00")` | `@2026-09-03T08:30Z` |
| `convert<datetime>("2026-09-03T09:30")` | Fails: no offset, so no instant |
| `convert<civil_datetime>("2026-09-03T09:30")` | `@2026-09-03T09:30` |
| `convert<date>("2026-02-29")`; `convert<date>("20260903")` | Fails |
| `convert<duration>("-1.5s")` | `-1500ms` |
| `convert<date>(@2026-09-03T00:30+01:00[Europe/London])` | `@2026-09-03` |
| `convert<date>(@2026-09-03T00:30+01:00)` | `@2026-09-02`, in UTC |
| `convert<datetime>{unit: 1s}(1788427800)` | Proposed: `@2026-09-03T09:30Z` |

The conversions of OPS-19 that `hgl/` does not declare yet (hgl_core#1046):

| From | To | Zone |
| --- | --- | --- |
| `str` | `time`, `zoned_datetime`, `timezone` | In the text |
| `zoned_datetime`, `timezone` | `str` | In the text |
| `datetime` | `zoned_datetime` | Given |
| `datetime` | `time`; `date`, `time` and `civil_datetime` in a zone | UTC for `time` with none given |
| `civil_datetime` | `datetime`, `zoned_datetime` | Given |
| `civil_datetime`, `zoned_datetime` | `time` | Its own clock |
| `zoned_datetime` | `datetime` | Its own |

Accepted illustration of OPS-15 for a tuple, a fragment
(`core_conformance.tuple_arithmetic`):

```hgl
test tuple_part_by_part {
    let count: tuple<i64, str> = (1, "a")
    assert count + count == (2, "aa")
    assert count * 2 == (2, "aa")

    let sized: tuple<f64, i64?> = (1.0, 2)
    let unsized: tuple<f64, i64?> = (1.0, null)
    assert sized + sized == (2.0, 4)            # `+` of `i64`
    assert sized + unsized == (2.0, null)
    assert -unsized == (-1.0, null)
}
```

Accepted illustration of OPS-15 for a struct, a fragment; conformance planned:

```hgl
struct Quote {
    bid: f64
    ask: f64
}

struct Order {
    price: f64
    size: i64?
}

test part_by_part {
    let quote = Quote(bid: 1.0, ask: 2.0)
    let move = Quote(bid: 0.5, ask: 0.5)
    assert quote + move == Quote(bid: 1.5, ask: 2.5)
    assert quote * 2.0 == Quote(bid: 2.0, ask: 4.0)
    assert -move == Quote(bid: -0.5, ask: -0.5)

    let sized = Order(price: 1.0, size: 2)
    let unsized = Order(price: 1.0, size: null)
    assert sized + sized == Order(price: 2.0, size: 4)         # `+` of `i64`
    assert sized + unsized == Order(price: 2.0, size: null)
    assert unsized + sized == Order(price: 2.0, size: null)
    assert -sized == Order(price: -1.0, size: -2)
    assert -unsized == Order(price: -1.0, size: null)
}
```

Deliberate source rejections under OPS-15 (`operator.no_candidate`):

- `sizes / 2` for a struct or a tuple `sizes` whose parts are each an `i64`
  (`conformance.language.rejected::tuple_quotient_of_integers`).
- `count - count`, since two `str` have no `-`
  (`conformance.language.rejected::tuple_difference_with_text`).
- `lamps + lamps` for a `tuple<i64, Lamp?>`, in a program that declares `Lamp`
  and supplies `+` for `Lamp?` alone. A `+` for `Lamp` satisfies the requirement
  (`conformance.language.rejected::tuple_sum_with_an_operator_of_the_nullable`).

Accepted illustration of OPS-18, a fragment
(`core_conformance.tolerance_in_values`):

```hgl
test parts_within_a_tolerance {
    assert [0.333, 0.667] =={abs: 0.01} [0.33, 0.67]
    assert [0.333, 0.667] !={abs: 0.01} [0.33]                # the length is exact
    assert ("a", 0.333) =={abs: 0.01} ("a", 0.33)
    assert ("a", 0.333) !={abs: 0.01} ("b", 0.333)            # a text is exact
    let book: dict<str, f64> = {"a": 0.333}
    assert book =={abs: 0.01} {"a": 0.33}
    assert book !={abs: 0.01} {"b": 0.333}                    # a key is exact
}
```

Deliberate source rejections under OPS-18 (`operator.no_candidate`):

- `left =={abs: 0.25} right` for a `str`
  (`conformance.language.rejected::a_text_alone_takes_no_tolerance`).
- `a !={rel: 0.25} b` for two values of a struct with a `compare_` of its own
  (`conformance.language.rejected::an_own_comparison_takes_no_tolerance`).
- `a =={abs: 0.25} b` for two values of a `result` or of a `T?` type that a
  program declares a `compare_` for, where the type held takes no tolerance
  (`conformance.language.rejected::a_result_with_its_own_comparison_takes_no_tolerance`,
  `conformance.language.rejected::a_nullable_with_its_own_comparison_takes_no_tolerance`).
