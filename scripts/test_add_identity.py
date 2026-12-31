"""RED-6/7. A singleton reduction can skip the declared identity entirely."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AdditionIdentityTest(unittest.TestCase):
    def test_f64_identity_preserves_negative_zero(self):
        for path in ("hgl/core/core.hgl", "spec/mapping.md"):
            with self.subTest(path=path):
                source = (ROOT / path).read_text(encoding="utf-8")
                clauses = re.findall(
                    r"^export operator add_\b[^\n]*\n((?:\s*properties<[^}]+}\s*)+)",
                    source, re.MULTILINE,
                )
                self.assertEqual(len(clauses), 1)
                identities = re.findall(
                    r"properties<f64>\s*{[^}]*\bidentity\s*=\s*([^,}\s]+)", clauses[0]
                )
                self.assertEqual(identities, ["-0.0"])


if __name__ == "__main__":
    unittest.main()
