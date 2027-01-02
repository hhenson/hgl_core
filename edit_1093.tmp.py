from pathlib import Path

native = Path("hgl/native/scalar_operators.hgl")
text = native.read_text()
old = """native const fn _is_null<T>(value: T?) -> bool
native const fn _is_present<T>(value: T?) -> bool
native const fn _is_null_at<T>(value: endpoint<T?>) -> bool
native const fn _is_present_at<T>(value: endpoint<T?>) -> bool
native const fn _is_present_atomic<T>(value: endpoint<atomic<T?>>) -> bool"""
new = """const fn _is_null<T>(value: T?) -> bool => !(value is T)
const fn _is_present<T>(value: T?) -> bool => value is T"""
assert text.count(old) == 1
native.write_text(text.replace(old, new))

for name in ["collection_text.hgl", "core.hgl", "delta_text.hgl", "filters.hgl", "mapping.hgl", "tolerance.hgl"]:
    path = Path("hgl/core") / name
    text = path.read_text()
    text = text.replace("_is_null_at", "_is_null")
    text = text.replace("_is_present_at", "_is_present")
    text = text.replace("_is_present_atomic", "_is_present")
    path.write_text(text)

mapping = Path("hgl/core/mapping.hgl")
text = mapping.read_text()
text = text.replace("if join == Join.inner", "if join is Join.inner")
text = text.replace("if join == Join.outer", "if join is Join.outer")
mapping.write_text(text)
