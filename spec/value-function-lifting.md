# Value-function lifting observations

Status: LIFT-1 through LIFT-23 are agreed.
See the [scalar lifting cases](../tests/conformance/runtime/lifted_inputs.hgl) and
[collection cases](../tests/conformance/runtime/collection_ticks.hgl).

The [language rules FN-6 and FN-11 through FN-13](https://github.com/hhenson/hgl_spec/blob/main/spec/language/functions-and-phases.md)
own source interpretation. Core owns the following runtime expectations.

- **LIFT-1.** Ordinary validity comes from each input type's contract; lifting
  adds no fixed-size condition to an unsized list and asks no element of it
  to be valid. LIFT-11 gives the child that holds a helper back.

## Defaulted temporal argument

Accepted value-function fragment:

```hgl
const fn scale(value: f64, factor: f64 = 2.0) -> f64 => value * factor
```

In composition, supply temporal inputs for both parameters. Initially both are
invalid; a dash below means no publication, not invalidation.

- **LIFT-2.** Valid inputs retain their values across silence. The expected
  output at each cycle is:

| Cycle | Value publication | Factor publication | Expected output |
| --- | --- | --- | --- |
| 0 | 1.0 | — | 2.0, using the default factor |
| 1 | — | 4.0 | 4.0, using retained value 1.0 |
| 2 | 3.0 | — | 12.0, using retained factor 4.0 |
| 3 | 3.0 | — | 12.0, including the repeated publication |

## Aggregate argument

Accepted value-function fragment:

```hgl
const fn total(values: list<f64>) -> f64 {
    var sum: f64 = 0.0
    for value in values {
        sum += value
    }
    return sum
}
```

- **LIFT-3.** For an unsized temporal list of `f64`, invoke `total` with
  the current ordinary list when `valid(list_value)` holds. A fixed
  list fits the same parameter (TYPE-10) and needs `all_valid` (LIFT-11).
  A valid `[1.0, 2.0, 3.0]` yields 6.0. Changing the second element to
  5.0 yields 9.0. The helper is invoked once with the list; no per-element lifting
  is introduced.

## Further conformance observations

- **LIFT-4.** A required non-nullable input without a default that is invalid
  causes no helper invocation or output publication.
- **LIFT-5.** When a nullable input without a default is invalid and other
  required inputs are valid, invoke with null.
- **LIFT-6.** When a defaulted input is invalid and other required inputs are
  valid, invoke with the declared default.
- **LIFT-7.** When an input admitting null has a default and publishes a valid
  null, invoke with null, without selecting the default.
- **LIFT-8.** With no input notification to an existing lifted node, but a
  fallback available, the fallback alone creates no evaluation or tick.
- **LIFT-9.** When a valid unsized list changes length, use the current list;
  no required N is inferred.
- **LIFT-10.** When a valid empty unsized list is passed to `total`, invoke and
  publish 0.0.
- **LIFT-11.** A struct, tuple, fixed-size list or window that is valid
  but not all valid prevents invocation (END-8, END-9). An invalid input
  follows LIFT-4 to LIFT-6. There is also no invocation while a
  child of an input, or a child of a child however deep, is a struct, tuple,
  fixed-size list or window that is valid and not all valid: a field, a
  position, an element of an unsized list and an entry of a dictionary
  alike, optional or not (the language's FN-11).
- **LIFT-12.** When a parameter with a default is given a struct, tuple,
  fixed-size list or window that is valid and not all valid, there is no
  invocation: the default binds for an input that is not valid, and not for
  this one (the language's FN-11).
- **LIFT-13.** For a struct that is all valid with an optional field never
  published (END-7), invoke with that field null.
- **LIFT-14.** When a temporal input changes after a returned value is
  retained, the earlier retained result remains unchanged.
- **LIFT-15.** When a helper uses an admitted borrowed view, the view stays
  within its permitted lifetime; lifting does not grant ownership.

## Explicit nullable values

Accepted value-function fragment using the language's `T?` annotation:

```hgl
const fn nullable_probe(trigger: i64, value: f64? = 2.0) -> f64? => value
```

Supply temporal arguments for both parameters. `trigger` provides the indicated
notification while `value` exercises nullable/default binding.

- **LIFT-16.** At each `trigger` publication, `nullable_probe` publishes the
  result for `value`:

| Value input at a trigger publication | Expected published result |
| --- | --- |
| Invalid | 2.0 from the declared default |
| Valid null | A present null value |
| Valid 3.0 | 3.0 |

- **LIFT-17.** With the same nullable parameter and no default, invalid value
  input binds and publishes null on an admitted trigger publication.
- **LIFT-18.** A valid null publication is data, not silence or invalidity.
- **LIFT-19.** A guarded helper returning f64 instead may map a valid null to a
  non-null value, as in the language's `value_or_zero` illustration.
- **LIFT-20.** The language distinguishes `list<f64?>` from `list<f64>?`; type
  syntax does not add a recursive `all_valid` condition to ordinary
  unsized-list admission. The [input binding cases](../tests/conformance/runtime/input_bindings.hgl)
  cover invalidating a previously valid defaulted input.

## Aggregate validity and retention controls

- **LIFT-21.** For the language's `count_items(values: list<f64>) -> i64` value
  helper, use a fixture exposing a valid unsized list of length 2 with one
  invalid child. `all_valid` is false. One invocation reads only length and
  publishes 2. When that child becomes valid, another invocation publishes 2
  again; adding a valid third child later publishes 3. No invalid child payload
  is read, no fixed size is inferred, and no elementwise calls replace the
  whole-list invocation.
- **LIFT-22.** For the language's `keep_value(values: list<i64>) -> list<i64>`
  helper, retain R0 from complete valid input `[1, 2]`, then publish `[1, 7]`
  and retain R1. R0 remains `[1, 2]`; R1 is `[1, 7]`. The retained results must
  not alias subsequently changing producer storage.
- **LIFT-23.** A provider-declared view limited to its supplying invocation
  cannot itself be retained beyond that invocation. Source/provider lifetime
  checking must reject such an escape; retaining a permitted independent owning
  value is accepted. The [retained list case](../tests/conformance/runtime/collection_ticks.hgl)
  exercises the owning result. The view a declaration can state is an
  `endpoint<T>` parameter of a native value function (the language's FN-8,
  TIME-9), and the [endpoint cases](../tests/conformance/language/rejected/endpoint_escapes.hgl)
  check that source gives it no other place. What a provider does with it
  inside the call is the provider's, and has no case.
