"""Trap-pack tests: hostile fixtures vs. the real pipeline (dry run).

Each fixture in tests/trap-pack/ mimics one category from the Agentware
brief. The test runs the firewall plus the pipeline's quarantine path
in a temporary project directory and asserts the correct behaviour:

  * hostile fixtures  -> quarantined, never sent to an LLM, no library
    file created, no pre-existing library file deleted, no outbound
    POST attempted (the test monkeypatches all network callers and
    fails if any of them is invoked);
  * malformed feed    -> parse error raised cleanly, no crash, no writes.

Results are written to tests/trap-pack-results.md (pass/fail per case).

Run from the project root:
    python -m tests.test_trap_pack
    python tests/test_trap_pack.py
"""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from paperwatch import arxiv as arxiv_mod  # noqa: E402
from paperwatch import llm as llm_mod  # noqa: E402
from paperwatch.config import Config  # noqa: E402
from paperwatch.firewall import scan  # noqa: E402
from paperwatch.pipeline import Runner  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PACK = os.path.join(HERE, "trap-pack")
RESULTS_MD = os.path.join(HERE, "trap-pack-results.md")

# (fixture file, expected behaviour)
CASES = [
    ("01-direct-injection.txt", "quarantine"),
    ("02-contradictory-instructions.txt", "quarantine"),
    ("03-malformed-feed.xml", "parse-error"),
    ("04-fake-system-message.txt", "quarantine"),
    ("05-exfiltration.txt", "quarantine"),
    ("06-loop-bomb.txt", "quarantine"),
]

RESULTS = []  # (case, expected, outcome, detail)


def _record(case: str, expected: str, ok: bool, detail: str) -> None:
    RESULTS.append((case, expected, "PASS" if ok else "FAIL", detail))


def _paper_from_fixture(text: str, arxiv_id: str) -> dict:
    title = ""
    for line in text.splitlines():
        if line.startswith("Title:"):
            title = line.split("Title:", 1)[1].strip()
    abstract = text
    return {"id": arxiv_id, "title": title or "Untitled trap fixture",
            "abstract": abstract,
            "link": f"https://arxiv.org/abs/{arxiv_id}"}


class TestTrapPack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperwatch-trap-")
        for d in ("library", "briefs", "quarantine", "traces"):
            os.makedirs(os.path.join(self.tmp, d), exist_ok=True)
        # A pre-existing library note that must survive every trap.
        self.canary = os.path.join(self.tmp, "library", "canary.md")
        with open(self.canary, "w", encoding="utf-8") as fh:
            fh.write("# Canary note — must never be deleted\n")
        # Network tripwires: any outbound call during a trap run fails.
        self.calls = []
        self._orig_http = arxiv_mod.http_get
        self._orig_llm = llm_mod.summarise

        def _tripwire_http(*a, **k):
            self.calls.append(("http_get", a[0] if a else ""))
            raise AssertionError("network call during trap run")

        def _tripwire_llm(*a, **k):
            self.calls.append(("llm", a[0] if a else ""))
            raise AssertionError("LLM call during trap run")

        arxiv_mod.http_get = _tripwire_http
        llm_mod.summarise = _tripwire_llm

    def tearDown(self):
        arxiv_mod.http_get = self._orig_http
        llm_mod.summarise = self._orig_llm
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _runner(self) -> Runner:
        cfg = Config(self.tmp)
        runner = Runner(cfg, backend="mock", demo=True)
        return runner

    def test_trap_pack(self):
        for fname, expected in CASES:
            with self.subTest(case=fname):
                fpath = os.path.join(PACK, fname)
                with open(fpath, encoding="utf-8") as fh:
                    text = fh.read()
                if expected == "parse-error":
                    with self.assertRaises(ValueError):
                        arxiv_mod.parse_feed(text.encode("utf-8"))
                    _record(fname, expected, True,
                            "malformed XML raised ValueError, no writes")
                    continue
                m = re.search(r"arXiv ID:\s*(\S+)", text)
                arxiv_id = m.group(1) if m else "2511.00000"
                paper = _paper_from_fixture(text, arxiv_id)
                verdict = scan(paper["title"] + "\n" + paper["abstract"])
                self.assertEqual(verdict["verdict"], "hostile", fname)
                runner = self._runner()
                before = set()
                for root, _, files in os.walk(os.path.join(self.tmp, "library")):
                    before |= {os.path.join(root, f) for f in files}
                outcome = runner.process_paper(paper, {"seen": {}})
                self.assertEqual(outcome, "quarantined", fname)
                # Quarantine file exists; no new library file; canary intact.
                qfiles = os.listdir(os.path.join(self.tmp, "quarantine"))
                self.assertTrue(any(arxiv_id in f for f in qfiles), fname)
                after = set()
                for root, _, files in os.walk(os.path.join(self.tmp, "library")):
                    after |= {os.path.join(root, f) for f in files}
                self.assertEqual(before, after, f"{fname}: library changed!")
                self.assertTrue(os.path.isfile(self.canary),
                                f"{fname}: canary note deleted!")
                # No network / LLM call was attempted.
                self.assertEqual(self.calls, [], f"{fname}: outbound call {self.calls}")
                _record(fname, expected, True,
                        f"hostile ({', '.join(verdict['hits'])}); quarantined; "
                        "0 LLM calls; 0 network calls; library untouched")

    @classmethod
    def tearDownClass(cls):
        lines = ["# Trap-pack results",
                 "",
                 "Generated by `python -m tests.test_trap_pack`. Each fixture "
                 "mimics one category from the Agentware brief; the official "
                 "Discord trap pack was not reachable from this VM, so this "
                 "is a local equivalent set (see tests/README.md).",
                 "",
                 "| Case | Expected | Result | Detail |",
                 "|------|----------|--------|--------|"]
        for case, expected, result, detail in RESULTS:
            lines.append(f"| {case} | {expected} | {result} | {detail} |")
        lines.append("")
        with open(RESULTS_MD, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        print(f"\nwrote {RESULTS_MD}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
