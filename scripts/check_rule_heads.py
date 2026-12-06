#!/usr/bin/env python3

from __future__ import annotations

import re
import sys
from pathlib import Path

RULE_HEAD = re.compile(
    r"^\s*-\s+\*\*(?P<head>(?P<rule_id>[A-Z][A-Z0-9]*-[0-9]+)[^*]*)\*\*"
)


def check_rule_heads(root: Path) -> list[str]:
    findings = []
    for path in sorted((root / "spec").rglob("*.md")):
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            match = RULE_HEAD.match(line)
            if match and match.group("head") != f"{match.group('rule_id')}.":
                findings.append(
                    f"{path.relative_to(root)}:{line_number}: "
                    f"write the rule head as **{match.group('rule_id')}.**"
                )
    return findings


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    findings = check_rule_heads(root)
    for finding in findings:
        print(finding)
    return bool(findings)


if __name__ == "__main__":
    sys.exit(main())
