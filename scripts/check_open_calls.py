#!/usr/bin/env python3
"""CORE-11. Run from the repository root with the path to hgl."""

import json
import subprocess
import sys


def main(hgl: str) -> int:
    # The compiler's exit status covers diagnostics only.
    check = subprocess.run(
        [hgl, "check", "--open-calls", "--quiet", "hgl"], stdout=subprocess.PIPE
    )
    if check.returncode:
        # Show why: the captured report, then the diagnostics that --quiet may hide.
        print(f"hgl check --open-calls failed with exit {check.returncode}", file=sys.stderr)
        print(check.stdout.decode("utf-8", "replace"), file=sys.stderr, flush=True)
        subprocess.run([hgl, "check", "hgl"], stdout=sys.stderr)
        return check.returncode
    report = json.loads(check.stdout)
    if report != {"version": 1, "calls": []}:
        print(json.dumps(report, indent=2), file=sys.stderr)
        return 1
    print("CORE-11 passed. No open or undecided calls.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
