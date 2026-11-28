"""Unit tests for the LLM summary parser (llm.parse_summary).

Run from the project root:  python -m tests.test_llm_parse

Regression: 2026-11-28 — a real Gemini reply that used **bold** section
headers parsed to empty sections (arXiv 2611.34646). Bold headers must
be recognised, and an unstructured reply must never produce a note with
four empty sections.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from paperwatch.llm import parse_summary  # noqa: E402


class TestParseSummary(unittest.TestCase):
    def test_bold_headers(self):
        text = (
            "**Problem**\n"
            "Monitors are evaluated with weak attacks.\n"
            "**Method**\n"
            "We varied attack policies across 30 tasks.\n"
            "**Key result**\n"
            "False negative rates ranged from 0.5% to 20.8%.\n"
            "**Why it matters**\n"
            "Weak evaluations give false confidence.\n"
            "**Notes**\n"
            "- one\n- two\n"
        )
        out = parse_summary(text, "T")
        self.assertIn("weak attacks", out["problem"])
        self.assertIn("30 tasks", out["method"])
        self.assertIn("20.8%", out["key_result"])
        self.assertIn("false confidence", out["why_it_matters"])
        self.assertEqual(out["notes"], ["one", "two"])

    def test_bold_headers_with_colons(self):
        text = "**Problem:**\nSomething is broken.\n**Method:**\nWe fix it.\n"
        out = parse_summary(text, "T")
        self.assertIn("broken", out["problem"])
        self.assertIn("fix", out["method"])

    def test_plain_and_hash_headers(self):
        text = "## Problem\nP.\n## Method\nM.\n## Key result\nK.\n## Why it matters\nW.\n"
        out = parse_summary(text, "T")
        self.assertEqual(out["problem"], "P.")
        self.assertEqual(out["method"], "M.")
        self.assertEqual(out["key_result"], "K.")
        self.assertEqual(out["why_it_matters"], "W.")

    def test_unstructured_falls_back_to_notes(self):
        text = "This paper does interesting things.\nIt has no sections at all."
        out = parse_summary(text, "T")
        self.assertEqual(out["problem"], "")
        self.assertTrue(len(out["notes"]) >= 2)
        self.assertIn("interesting things", out["notes"][0])

    def test_empty_input(self):
        out = parse_summary("", "T")
        self.assertEqual(out["problem"], "")

    def test_header_synonyms(self):
        # Regression 2026-11-28: a real Coarena reply used synonyms and
        # parsed to one filled section + three empty ones.
        text = (
            "**Problem**\nP.\n**Methodology**\nM.\n**Key Results**\nK.\n"
            "**Significance**\nW.\n**Takeaways**\n- t1\n"
        )
        out = parse_summary(text, "T")
        self.assertEqual(out["problem"], "P.")
        self.assertEqual(out["method"], "M.")
        self.assertEqual(out["key_result"], "K.")
        self.assertEqual(out["why_it_matters"], "W.")
        self.assertEqual(out["notes"], ["t1"])

    def test_numbered_and_inline_headers(self):
        text = (
            "1. Problem: Something is broken.\n"
            "2) Method: We fix it.\n"
            "**Key result:** It works.\n"
            "Why it matters: trust.\n"
        )
        out = parse_summary(text, "T")
        self.assertIn("broken", out["problem"])
        self.assertIn("fix", out["method"])
        self.assertIn("works", out["key_result"])
        self.assertIn("trust", out["why_it_matters"])

    def test_body_sentence_not_a_header(self):
        text = (
            "**Problem**\n"
            "Existing frameworks lack standardized ways to benchmark agents.\n"
            "Results show that the approach works in practice.\n"
            "**Method**\nM.\n**Key result**\nK.\n**Why it matters**\nW.\n"
        )
        out = parse_summary(text, "T")
        self.assertIn("Results show", out["problem"])
        self.assertEqual(out["method"], "M.")

    def test_inline_notes_rescued(self):
        # Regression 2026-11-28: a real Coarena reply appended the notes
        # inside "Why it matters" (arXiv 2611.33030) instead of a
        # separate Notes section.
        text = (
            "**Problem**\nP.\n**Method**\nM.\n**Key result**\nK.\n"
            "**Why it matters**\nIt is useful. "
            "**Notes (3 bullets)** * first * second * third\n"
        )
        out = parse_summary(text, "T")
        self.assertEqual(out["why_it_matters"], "It is useful.")
        self.assertEqual(out["notes"], ["first", "second", "third"])

    def test_plain_word_notes_not_split(self):
        text = (
            "**Problem**\nP.\n**Method**\nM.\n**Key result**\nK.\n"
            "**Why it matters**\nThe paper notes that this matters.\n"
        )
        out = parse_summary(text, "T")
        self.assertIn("notes that this matters", out["why_it_matters"])
        self.assertEqual(out["notes"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
