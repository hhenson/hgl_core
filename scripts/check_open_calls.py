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
        print(f"CORE-11 compiler check exited {check.returncode}.", file=sys.stderr)
        if check.stdout:
            print(check.stdout.decode(errors="replace"), file=sys.stderr, end="")
        return check.returncode
    report = json.loads(check.stdout)
    if report != {"version": 1, "calls": []}:
        print(json.dumps(report, indent=2), file=sys.stderr)
        return 1
    print("CORE-11 passed. No open or undecided calls.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
