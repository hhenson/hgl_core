"""Run one partition of the plan and reuse its fresh module binaries for stream checks."""

import argparse
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

import check_run_output as streams
from check_test_selection import parse_case_lines
from conformance_plan import CORE, STEPS, Plan, compare


def check_gaps(text, gaps):
    data = tomllib.loads(gaps.read_text(encoding="utf-8"))
    expected = {name: reason for reason, names in data.items()
                if reason != "rejections" for name in names}
    summary = re.search(r"(?m)^executable cases: \d+ passed, 0 failed, (\d+) not run$", text)
    rows = re.findall(r"(?m)^not run +executable +([^\n]+)\n    (.+)$", text)
    if (not rows or not summary or int(summary[1]) != len(rows)
            or len(rows) != len(re.findall(r"(?m)^not run +", text))):
        raise ValueError("unexpected unsupported case summary")
    for name, detail in rows:
        match = re.fullmatch(r".+\.hgl:\d+:\d+: the hgraph target does not write (.+) yet", detail)
        if not match or expected.get(name) != match[1]:
            raise ValueError(f"unexpected not-run case {name}: {detail}")


def check_report(sites, text):
    rows = parse_case_lines(text)
    if any(outcome == "FAILED" for outcome, _, _ in rows):
        raise ValueError("failed case")
    expected = []
    for site in sites:
        if site.kind == "output":
            continue
        if site.kind == "example":
            continue
        identity = site.name
        if site.kind == "rejection" and not any(
                kind == "rejection" and name == identity for _, kind, name in rows):
            identity = f"{site.path}:{site.line}"
        expected.append((site.kind, identity))

    named = set(expected)
    actual = []
    examples = []
    for _, kind, name in rows:
        if kind == "rejection" and ".hgl:" in name:
            name = name.split()[0]
        if kind == "executable" and (kind, name) not in named:
            examples.append(name)
        else:
            actual.append((kind, name))
    if len(examples) != sum(s.kind == "example" for s in sites) or len(set(examples)) != len(examples):
        raise ValueError(f"unexpected example inventory ({len(examples)} reported): {examples[:5]}")
    if expected or actual or not examples:
        compare(expected, actual)


def run(args):
    plan = Plan(Path("."))
    selected = set(plan.sources)
    if args.selection:
        selected = set(map(Path, json.loads(args.selection.read_text(encoding="utf-8"))))
        if not plan.rows(selected) or selected - plan.sources.keys():
            raise ValueError("empty or invalid pack selection")
    step = args.step
    paths = plan.steps[step] & selected
    mac = sys.platform == "darwin"
    if mac:
        # The Mac has no C++ step to pick up mixed programs.
        paths = plan.expand({plan.sources[s.path][0] for s in plan.rows(selected)
                             if s.kind == "rejection"})
    sites = [s for s in plan.rows(paths) if not mac or s.kind == "rejection"]
    if not sites:
        if selected == plan.sources.keys():
            raise ValueError(f"{step}: empty full selection")
        print(f"{step}: no work in this partition")
        return
    with tempfile.TemporaryDirectory(dir=os.environ["HGL_AI_BUILD_DIR"]) as scratch:
        keep = Path(scratch) / "kept"
        command = plan.command(step, paths, keep)
        command[0] = args.hgl
        print(f"{step}: {len(sites)} checks from {len(paths)} source files", flush=True)
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace")
        print(done.stdout, end="", flush=True)
        if done.returncode == 2 and step == CORE:
            check_gaps(done.stdout, args.gaps)
        elif done.returncode:
            raise SystemExit(done.returncode)
        elif re.search(r"(?m)^not run +", done.stdout):
            raise ValueError("unexpected not-run cases")
        check_report(sites, done.stdout)
        wanted = {s.name for s in sites if s.kind == "output"}
        if wanted and streams.check(keep, [c for c in plan.outputs if c.name in wanted]):
            raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=STEPS)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--hgl", default="toolchain/bin/hgl")
    parser.add_argument("--gaps", type=Path, default=Path("toolchain/unsupported_cases.toml"))
    start = time.monotonic()
    try:
        run(parser.parse_args())
    finally:
        usage = [resource.getrusage(who) for who in (resource.RUSAGE_CHILDREN, resource.RUSAGE_SELF)]
        cpu = sum(u.ru_utime + u.ru_stime for u in usage)
        print(f"conformance: {cpu:.2f} processor seconds, {time.monotonic()-start:.2f} wall seconds")
