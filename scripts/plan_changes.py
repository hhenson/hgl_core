"""Build the pack's selection, or replay the six first-parent changes ending at --history REV."""

import argparse
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import check_run_output as streams
from conformance_plan import Plan


def git(*args):
    return subprocess.check_output(["git", *args], encoding="utf-8")


def changes(base, head):
    fields = git("diff", "--no-renames", "--name-status", "-z", base, head, "--").split("\0")
    for status, name in zip(fields[::2], fields[1::2]):
        old = None
        if status == "M" and (name.startswith("hgl/") or name == str(streams.EXPECTATIONS)):
            old = git("show", f"{base}:{name}")
        yield status, name, old


def report(plan, selected, replay=False):
    for step, paths in plan.steps.items():
        rows = plan.rows(paths & selected)
        print(step, dict(Counter(s.kind for s in rows)))
        if replay:
            for site in rows:
                print("selected", site.label())
    if not replay:
        for site in plan.rows(plan.sources.keys() - selected):
            print("landing group", site.label())


def history(rev):
    commits = git("rev-list", "--first-parent", "--max-count=7", rev).splitlines()
    if len(commits) != 7:
        raise ValueError("need six landed changes and their base")
    for head, base in zip(commits, commits[1:]):
        print("replay", head, "from", base, flush=True)
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            # Read only regular source and expectation blobs, never execute
            # scripts or follow links from the historical tree.
            names = git("ls-tree", "-r", "--name-only", "-z", head, "--", "tests", "hgl")
            for name in names.split("\0"):
                path = Path(name)
                if path.suffix != ".hgl" and path != streams.EXPECTATIONS:
                    continue
                if path.is_absolute() or ".." in path.parts:
                    raise ValueError(name)
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(git("show", f"{head}:{name}"), encoding="utf-8")
            plan = Plan(root)
            report(plan, plan.select(changes(base, head)), replay=True)


def pack(output):
    plan = Plan(Path("."))
    print("full inventory matches partition", dict(Counter(s.kind for s in plan.sites)))
    purpose = os.environ.get("HGL_AI_BUILD_PURPOSE")
    base = os.environ.get("HGL_AI_BUILD_BASE", "")
    delta = None
    if not purpose or not base:
        print("available scope inputs:", sorted(
            key for key in os.environ if key.startswith("HGL_AI_")
            and re.search("PURPOSE|BASE|CHANGE|TRIGGER|EVENT", key)))
    if purpose == "pull-request" and re.fullmatch("[0-9a-f]{40}", base):
        try:
            delta = list(changes(base, "HEAD"))
        except subprocess.CalledProcessError:
            print("base unavailable, using full selection")
    else:
        print("no pull-request base supplied, using full selection")
    selected = plan.select(delta)
    report(plan, selected)
    output.write_text(json.dumps(sorted(map(str, selected))), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--history")
    mode.add_argument("--pack", type=Path)
    args = parser.parse_args()
    if args.history:
        history(args.history)
    else:
        pack(args.pack)
