#!/bin/sh
# Runs one conformance pack, `language` or `runtime`, for recipes/hgl_core.toml
# with the compiler and SDK of its step `compiler`, hgraph-deps and g++-15.
# Core's own examples run in the step core-conformance-cpp, so `--test-path`
# keeps them out of the count.
set -eu
step="conformance-$1-cpp"
env_file="$HGL_AI_BUILD_DIR/hgl-core-compiler.env"
[ -f "$env_file" ] || { echo "$step: $env_file missing" >&2; exit 1; }
hgl=$(sed -n 's/^HGL_BIN=//p' "$env_file" | head -n 1)
sdk=$(sed -n 's/^HGL_HGRAPH_SDK=//p' "$env_file" | head -n 1)
[ -x "$hgl" ] || { echo "$step: missing hgl at $hgl" >&2; exit 1; }
[ -f "$sdk/hgl-sdk.txt" ] || { echo "$step: missing SDK at $sdk" >&2; exit 1; }
export CXX=g++-15
export HGL_HGRAPH_DEPS="$HGL_SDK_HGRAPH_DEPS"
export LD_LIBRARY_PATH="$HGL_SDK_HGRAPH_DEPS/lib"
export HGL_HGRAPH_SDK="$sdk"
export PATH="$HGL_SDK_HGRAPH_DEPS/bin:$PATH"
pack="tests/conformance/$1"
exec "$hgl" test hgl "$pack" --target hgraph --test-path "$pack"
