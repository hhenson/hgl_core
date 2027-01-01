# Filters of errors and nulls

Status: FILT-1 through FILT-6 are agreed. The three are declared in
[`hgl/core/filters.hgl`](../hgl/core/filters.hgl).

## Scope and API

In composition a connection of `result<T, error>` or of `T?` is not given
where a connection of T is expected (the language's
[ERR-12 and ERR-15](https://github.com/hhenson/hgl_spec/blob/main/spec/language/errors-and-diagnostics.md)).
These three nodes give a reader the values, or the errors, alone.

| Core API | Contract |
| --- | --- |
| `ok_value<T, E>(value: result<T, E>) -> T` | The value of each success |
| `err_value<T, E>(value: result<T, E>) -> E` | The error of each failure |
| `not_null<T>(value: T?) -> T` | Each value that is not null |

`ok_value` and `err_value` are functions. `not_null` is an operator, with a
candidate each for a plain T, a `T?` and an `atomic<T?>` (FILT-6). All are
HGL over the rest of core.

They test nothing: `is_ok(r)`, `is_err(r)` and `p == null` over a
connection each give a connection of `bool`. They are temporal, so value
code and a hook do not call them (`call.role`): there
`if is_ok(r) { return r.value }` reads the value.

## Rules

- **FILT-1.** `ok_value(r)` publishes the value of each success of `r`,
  `err_value(r)` the error of each failure, and `not_null(p)` each value
  of `p` that is not null. Each drops the rest.
- **FILT-2.** A drop changes nothing: the output keeps its value and does
  not tick. So `ok_value` keeps the last value through a failure,
  `err_value` the last error through a success, and `not_null` the last
  value through a null. The output is not valid before the first value it
  is given.
- **FILT-3.** Where the input loses its value (END-4) the output loses its
  own, as `ok(x)` does with `x` (the language's ERR-15). A drop is no such
  loss.
- **FILT-4.** `ok_value` and `err_value` write each value whole, as a
  node's `return` of it does (the language's TIME-7). An equal `i64` or
  `error` ticks again, and a set equal to the one held does not.
- **FILT-5.** `not_null` passes on each change of its input. While `p`
  holds a value that is not null, `not_null(p)` holds the same: a `Quote?`
  whose `bid` alone is valid gives a `Quote` whose `bid` alone is. A growing
  list keeps its size on its first valid tick and on regaining validity,
  even where a silent resize left vacant positions. The first change
  after a null replaces all that the output held. A field, an
  entry, a position or a member that `p` does not then hold (the
  language's TYPE-9) is removed from the output in that cycle (END-3).
  A set equal to the one held before the null is no tick, as in FILT-4.
- **FILT-6.** A success that holds null is a success: `ok_value` of a
  `result<i64?, error>` is an `i64?` and publishes that null.
  T is an ordinary value type (the language's TYPE-12). A connection of
  such a T given to `not_null` comes out as it is. A window, a `signal` and
  an `atomic<T>` that cannot hold a null are none, and reject.
  A `result<T, error>` given to `not_null` where a T is expected is taken
  as a `T?` (the language's ERR-15), so its errors are dropped too;
  `ok_value` says that by its name. Where nothing says which T is expected,
  as in `let v = not_null(r)`, T is the result itself (GEN-2b), and nothing
  is dropped.
  E is any type a `result` may have, as for `is_ok`. `not_null` of an
  `atomic<T?>` is an `atomic<T>`, written whole.

## Examples

Accepted illustration, complete module:

```hgl
module examples.value_filters

errors { "price.negative" }

struct Quote {
    bid: i64
    ask: i64
}

# A zero withdraws the price.
fn quote(x: i64) -> result<i64, error> {
    inject out
    when {
        if x == 0 { invalidate(out) }
        else if x < 0 { return err(error(message: "negative price", code: "price.negative")) }
        else { return ok(x) }
    }
}

const fn text(problem: error) -> str => problem.message

fn is_held(price: i64) -> bool {
    when valid([]) { return valid(price) }
}

fn prices(x: i64) -> i64 => ok_value(quote(x))

fn problems(x: i64) -> str => text(err_value(quote(x)))

fn paid(p: i64?) -> i64 => not_null(p)

fn held(x: i64) -> bool => is_held(ok_value(quote(x)))

fn total(x: i64, fee: i64) -> i64 => ok_value(quote(x)) + fee

fn quoted(p: Quote?) -> Quote => not_null(p)

test value_filters {
    assert eval prices([-1, 5, -1, 5, 7]) == [_, 5, _, 5, 7]
    assert eval problems([5, -1, -1, 7]) == [_, "negative price", "negative price", _]
    assert eval paid([null, 5, null, 7]) == [_, 5, _, 7]
    assert eval held([-1, 5, -1, 0]) == [_, true, _, false]
    assert eval total([5, -1, _, 7], fee: [1, _, 2, _]) == [6, _, 7, 9]
}
```

In `held` the error of the third cycle wakes no reader, and the withdrawal
of the fourth does: the price is lost (FILT-2, FILT-3). In `total` a new fee
is added to the price kept.

`quoted(p)`, cycle by cycle (FILT-5):

| `p` publishes | `quoted(p)` holds | Its delta |
| --- | --- | --- |
| `bid` 7 alone | `bid` 7 | `delta<Quote>(bid: 7)` |
| `ask` 9 alone | `bid` 7, `ask` 9 | `delta<Quote>(ask: 9)` |
| null | `bid` 7, `ask` 9 | None: no tick |
| `bid` 8 alone | `bid` 8, and no `ask` | `delta<Quote>(bid: 8, removed: {"ask",})` |

Deliberate rejection: `const fn first(r: result<i64, error>) -> i64 =>
ok_value(r)` (`call.role`). Conformance planned.
