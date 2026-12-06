#!/usr/bin/env python3

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from check_rule_heads import check_rule_heads


class CheckRuleHeadsTests(unittest.TestCase):
    def check(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "spec").mkdir()
            (root / "spec" / "rules.md").write_text(text, encoding="utf-8")
            return check_rule_heads(root)

    def test_accepts_canonical_head_and_ignores_other_bold_text(self) -> None:
        self.assertEqual(
            self.check(
                "# Rules\n\n- **IDX-1.** Read identities.\n\n**IDX-1. Elsewhere.**\n"
            ),
            [],
        )

    def test_rejects_bold_title(self) -> None:
        findings = self.check("- **IDX-1. Read identities.** Read identities.\n")
        self.assertEqual(len(findings), 1)
        self.assertIn("spec/rules.md:1", findings[0])
        self.assertIn("**IDX-1.**", findings[0])

    def test_rejects_em_dash_title(self) -> None:
        findings = self.check("- **CORE-1 — Purpose.** Specify core.\n")
        self.assertEqual(len(findings), 1)
        self.assertIn("**CORE-1.**", findings[0])

    def test_rejects_missing_full_stop(self) -> None:
        self.assertEqual(len(self.check("- **LIFT-1** Invoke once.\n")), 1)


if __name__ == "__main__":
    unittest.main()
