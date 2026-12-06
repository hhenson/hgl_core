# Indexing and members

Status: IDX-1 through IDX-6 are agreed. `hgl/` exports `getitem_` and
`getattr_`, and does not yet declare core's candidates for the language's own
types or the write identities (`setitem_` and `setattr_`).

## Scope and API

The [language specification](https://github.com/hhenson/hgl_spec/blob/main/spec/language/generics-and-operators.md)
says which index and member reads bind `getitem_` and `getattr_` (GEN-19,
GEN-21), what ordinary-value reads yield (EXPR-7), how strict and fallback
dictionary lookups differ (ERR-6), and how temporal reads follow dynamic
selections (TIME-10). This contract defines core's two exported read
identities and their read obligations.

| Syntax | Identity | Contract |
| --- | --- | --- |
| `x[k]` | `getitem_(x, k)` | Element or value at index or key `k` |
| `x.name` | `getattr_(x, "name")` | Member `name` (`const name: str`) of `x` |

Exported declarations in `hgl/core/core.hgl`:

```hgl
export operator getitem_<C, K, V>(container: C, key: K) -> V
export operator getattr_<S, V>(value: S, const name: str) -> V
```

## Rules

- **IDX-1.** Read identities and bindings. `x[k]` binds `getitem_(x, k)`, and
  `x.name` binds `getattr_(x, "name")`, where `name` is a `str` constant (the
  language's GEN-19). `getattr_(x, name)` called with a constant `name` binds
  as `x.name` does. Assignments into a place (`x[k] = v`, `x.name = v`) bind
  neither identity (GEN-20). Nor does an ordinary-value place of the
  language's own types passed to a `var` parameter (FN-15), an implied member,
  or a qualified name (GEN-19).
- **IDX-2.** Reads that take no candidate. In a hook, a collection's child
  (`parts[i]`, `quote.bid`, including a `ref` parameter's child) is an
  endpoint and makes no call (ERR-14, TIME-9, FN-16). A property of a
  capability (CAP-1, TIME-8), a native type (NATIVE-6), or a `delta<T>`
  (TYPE-16), and `.value` and `.error` of a `result` (ERR-3) or `capture`
  (ERR-7), are the language's own forms and take no candidate (GEN-19).
- **IDX-3.** Lists and ordinary tuples. Core's value candidate of `getitem_`
  for a `list<V>` or `list<V, N>` takes an `i64` key `k` and returns the
  element at `k` (EXPR-7). An index below zero counts from the end (`n + k`).
  An index outside the list, at or past `n` or below `-n`, fails at runtime
  with `value.index_out_of_range`; a constant index outside `list<V, N>`
  rejects where compiled. Core's value candidate for an ordinary tuple takes
  a constant `i64` index and returns the element at that position (GEN-19,
  EXPR-7).
- **IDX-4.** Dictionaries. Core's value candidate of `getitem_` for
  `dict<K, V>` is a strict point-in-time read (the language's ERR-6): a
  present key returns its `V`, including a held `null` when `V` is nullable,
  and an absent key fails with `value.missing_key`. Fallback and `result`
  reads are `get(dictionary, key)` and `get(dictionary, key, fallback)`
  (ERR-6).
- **IDX-5.** Structs and errors. Core's value candidate of `getattr_` for a
  struct or an `error` takes a constant field name `name` and returns that
  field's value (GEN-19, EXPR-7). An `error`'s fields are read-only (GEN-20).
- **IDX-6.** Graph reads and program candidates. A program may declare a value
  candidate (`impl const fn`) or a temporal candidate (`impl fn`) of
  `getitem_` or `getattr_` for its own types, selected by GEN-5 (GEN-19). In
  composition, a structural projection selects the child connection through
  the temporal candidate, or lifts the value candidate (FN-6) where the type
  declares no temporal one; an atomic projection lifts the value candidate
  (GEN-19, GEN-21). A lifted value candidate follows FN-11 and FN-12: an
  input with a declared default or a nullable parameter contract binds its
  default or `null` when invalid on an admitted notification, every other
  input must satisfy ordinary `valid`, silent valid inputs retain their
  values, and a struct, tuple, fixed-size list, or window read whole
  requires `all_valid` (an incomplete one binds no fallback and invokes no
  call), while an unsized list or dictionary requires ordinary `valid`. Core's
  structural candidates select a child connection without creating a node
  for a constant struct field, tuple index, in-bounds `list<V, N>` index,
  or non-negative constant `list<V>` index (EXPR-7, GEN-19, GEN-21). Core's
  temporal candidate for a `dict<K, V>` or growing `list<V>` with a
  connection key or index (or a negative constant index on a growing
  `list<V>`) follows the selected child connection (TIME-10): a read at a
  key a dictionary has not, or a constant index a growing list has not, or
  where the key is not valid, is not valid until that child exists and is
  then that child's; on `list<V, N>` a connection index outside bounds fails
  the reading node with `value.index_out_of_range` (ERR-7), and a constant
  index outside `list<V, N>` or `atomic<list<V, N>>` rejects where compiled
  (GEN-21). A lifted value candidate fails its node in a cycle where the
  value read fails (GEN-21).

## Examples

Accepted illustration; built-in `getitem_` / `getattr_` candidates and
bracket/dot dispatch conformance remain planned:

```hgl
struct FlagBox {
    flag: bool
}

impl const fn getitem_(container: FlagBox, key: bool) -> bool => key
impl const fn getattr_(value: FlagBox, const name: str) -> bool => value.flag

test explicit_reads {
    let box = FlagBox(flag: true)
    assert getitem_(box, true)
    assert getattr_(box, "flag")
}
```
