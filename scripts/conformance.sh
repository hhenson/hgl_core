#!/bin/sh
exec python3 -B scripts/run_conformance.py "$@" --selection artifacts/pull-request-selection/selection.json
