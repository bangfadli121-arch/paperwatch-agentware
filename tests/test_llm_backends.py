"""Backend registry tests — all four backends registered, unknown rejected."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from paperwatch.llm import BACKENDS, summarise  # noqa: E402


class TestBackends(unittest.TestCase):
    def test_all_backends_registered(self):
        self.assertEqual(sorted(BACKENDS),
                         ["coarena", "connector", "env", "mock"])

    def test_unknown_backend_rejected(self):
        with self.assertRaises(ValueError):
            summarise("gpt-4", "T", "A", "")

    def test_mock_backend_still_works(self):
        out = summarise("mock", "T", "First sentence. Second sentence.", "")
        self.assertIn("problem", out)
        self.assertIn("method", out)


if __name__ == "__main__":
    unittest.main()
