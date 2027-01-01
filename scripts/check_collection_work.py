"""Count OPS-14 and COLL-9 loop visits and key writes in a temporary copy of core.

Run with the hgraph SDK and python3 -B scripts/check_collection_work.py HGL.
Pass a second argument pointing to an earlier hgl/ to measure it with the
same inputs. Counts exclude input construction and native work.

The original comparison counts all 2,080 growing entries against empty.
For sets it also visits and marks each member before counting. With two
equal growing sets that is 4,160 writes and 10,400 visits including lookup.

A key write puts one key in a temporary dictionary or in a resulting set.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from check_run_output import executable

MODULE = "core_conformance"
TICKS = 64
TOTAL = TICKS * (TICKS + 1) // 2
# `marked` and `still_marked` are in earlier cores, for a baseline.
SUBTRACTION = ("sub_", "members_without", "without_member", "marked", "still_marked")
KEY_WRITE = re.compile(r"(held\[member\] =|rest\[member\] =|_set_insert\()")
# Each tick probes the left once. Against a singleton on either side, visit at
# most one member of it and two of the growing set. For equal sets count both
# and look up each left member, after the counts that stopped at a limit: two
# visits a side at limit 1 (sizes 2 to 64), nine at limit 8 (sizes 9 to 64).
# A singleton less a growing set visits and keeps its one member. A growing
# set less its latest member visits all and writes the others and that member.
BUDGETS = {
    "growing_list": (TICKS, 0),
    "growing_dictionary": (TICKS, 0),
    "growing_set": (TICKS, 0),
    "unequal_sets": (4 * TICKS, 0),
    "singleton_below_growing_set": (4 * TICKS, 0),
    "equal_sets": (TICKS + 3 * TOTAL + 63 * 4 + 56 * 18, 0),
    "subtract_growing_set": (TICKS, TICKS),
    "subtract_latest_member": (TOTAL, TOTAL),
}


def instrument(core):
    for name, functions in (
        ("collection_order", ("compare_", "entry_count")),
        ("mapping", ("list_length",)),
        ("collections", SUBTRACTION),
    ):
        path = core / "core" / (name + ".hgl")
        lines = path.read_text(encoding="utf-8").splitlines()
        active = False
        for index, line in enumerate(lines):
            if line and not line.startswith(" "):
                active = any(f"const fn {fn}<" in line for fn in functions)
            if active and line.startswith("    for ") and "arg_keys" not in line:
                head, tail = line.split("{", 1)
                lines[index] = head + '{\n        write("v")'
                if tail.strip():
                    lines[index] += "\n        " + tail.strip()
            if active and name == "collections" and KEY_WRITE.search(line):
                lines[index] = KEY_WRITE.sub(r'write("w")\n        \1', lines[index])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def measure(hgl, source, scratch, baseline):
    core = shutil.copytree(source, scratch / "hgl")
    instrument(core)
    keep = scratch / "build"
    fixture = "tests/core_conformance/collection_work.hgl"
    command = [hgl, "test", str(core), fixture, "--target", "hgraph", "--keep", str(keep)]
    for name in BUDGETS:
        command.extend(["--test", f"{MODULE}::{name}"])
    subprocess.run(command, check=True)
    failed = False
    for name, (visits, writes) in BUDGETS.items():
        results = scratch / name
        output = subprocess.check_output(
            [executable(keep, MODULE), results, f"{MODULE}::{name}"], timeout=120
        )
        if results.read_text().splitlines() != ["start 0", "passed 0"]:
            raise RuntimeError(f"{name} did not pass")
        v, w = output.count(b"v"), output.count(b"w")
        print(f"{name}: {v} visits, {w} writes")
        if not baseline and (v < TICKS or v > visits or w > writes):
            print(f"expected {TICKS} to {visits} visits and at most {writes} writes")
            failed = True
    return failed


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        baseline = len(sys.argv) == 3
        source = Path(sys.argv[2] if baseline else "hgl")
        sys.exit(measure(sys.argv[1], source, Path(directory), baseline))
