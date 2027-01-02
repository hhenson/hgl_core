#!/bin/sh
# Runs one step of the conformance plan from the root of the pack. The steps
# that compile C++ share the packed SDK and the tester's hgraph-deps and g++-15.
set -eu
tar -xf artifacts/compiler/hgl.tar
case "$1" in
  *-cpp)
    tar -xf artifacts/compiler/sdk.tar
    export CXX=g++-15
    export HGL_HGRAPH_DEPS="$HGL_SDK_HGRAPH_DEPS"
    export LD_LIBRARY_PATH="$HGL_SDK_HGRAPH_DEPS/lib"
    set -- toolchain/with-sdk python3 -B scripts/run_conformance.py "$@" ;;
  *)
    set -- python3 -B scripts/run_conformance.py "$@" ;;
esac
exec "$@" --selection artifacts/pull-request-selection/selection.json
