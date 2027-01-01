"""Run one partition of the plan and reuse its fresh module binaries for stream checks."""

import argparse
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

import check_run_output as streams
import compiler_exceptions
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


def identity(site):
    return site.name if site.owner is None else f"{site.path}:{site.line} {site.owner}"


def summary(step, sites, text):
    """Tell the passes that rest on the list of compiler exceptions from the others."""
    passed = [name.strip() for name in
              re.findall(r"(?m)^passed[ \t]+(?:rejection|executable)[ \t]+([^\r\n]+)", text)]
    listed = {(Path(e["file"]), e["function"]) for e in compiler_exceptions.load()}
    known = {identity(s) for s in sites
             if s.kind == "rejection" and (s.path, s.name.rpartition("::")[2]) in listed}
    return (f"{step}: {len(passed)} passed, "
            f"of them {len(known.intersection(passed))} known exceptions")


def check_report(sites, text):
    rows = re.findall(
        r"(?m)^(passed|FAILED|not run)[ \t]+(rejection|executable)[ \t]+([^\r\n]+)", text
    )
    if any(outcome == "FAILED" for outcome, _, _ in rows):
        raise ValueError("failed case")
    actual = [(kind, name.strip()) for _, kind, name in rows]
    expected = []
    for site in sites:
        if site.kind == "output":
            continue
        kind = "executable" if site.kind == "example" else site.kind
        expected.append((kind, identity(site)))
    compare(expected, actual)


def run(args):
    plan = Plan(Path("."))
    selected = set(plan.sources)
    if args.selection and args.selection.is_file():
        paths = json.loads(args.selection.read_text(encoding="utf-8"))
        selected = set(map(Path, paths))
        if not plan.rows(selected) or selected - plan.sources.keys() or len(paths) != len(selected):
            raise ValueError("empty or invalid pack selection")
        if selected != plan.expand({plan.sources[p][0] for p in selected}):
            raise ValueError("partial program in pack selection")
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
    # The compiler may run in the copy, where a relative path names another directory.
    build = Path(os.environ["HGL_AI_BUILD_DIR"]).absolute()
    with tempfile.TemporaryDirectory(dir=build) as scratch:
        keep = Path(scratch) / "kept"
        command = plan.command(step, paths, keep)
        command[0] = args.hgl
        cwd = None
        if any(e["file"] in command for e in compiler_exceptions.load()):
            # The same relative paths and lines, with the codes the pin gives.
            cwd = Path(scratch) / "tree"
            compiler_exceptions.overlay(plan.root, cwd)
            # A bare name is looked up on PATH. A path is relative to the checkout.
            if found := shutil.which(args.hgl):
                command[0] = str(Path(found).absolute())
        print(f"{step}: {len(sites)} checks from {len(paths)} source files", flush=True)
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace", cwd=cwd)
        print(done.stdout, end="", flush=True)
        if done.returncode == 2 and step == CORE:
            check_gaps(done.stdout, args.gaps)
        elif done.returncode:
            raise SystemExit(done.returncode)
        elif re.search(r"(?m)^not run +", done.stdout):
            raise ValueError("unexpected not-run cases")
        check_report(sites, done.stdout)
        print(summary(step, sites, done.stdout), flush=True)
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
