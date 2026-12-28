"""Check the local install examples with the standard sibling checkout names."""
import re
import unittest
from pathlib import Path


class ClientExamples(unittest.TestCase):
    def test_sibling_checkout(self):
        root = Path(__file__).resolve().parents[1]
        for guide in ("README.md", "docs/api/index.html.md"):
            with self.subTest(guide=guide):
                text = (root / guide).read_text(encoding="utf-8")
                paths = re.findall(r"\.\./pyflapjack", text, re.IGNORECASE)
                self.assertIn("pip install -e ../pyFlapjack", text)
                self.assertEqual(set(paths), {"../pyFlapjack"})
                self.assertTrue((root / paths[0] / "pyproject.toml").is_file())


if __name__ == "__main__":
    unittest.main()
