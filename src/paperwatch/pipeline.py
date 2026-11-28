"""The sweep pipeline: one full Paperwatch run.

Order of operations per run (every step traced, status updated):
  1. kill check
  2. fetch arXiv per configured topic (or demo feed) -> dedupe vs state.json
  3. per new paper: kill check -> download PDF -> extract text ->
     FIREWALL scan (title + abstract + extracted text) ->
     hostile: quarantine + audit event, never sent to the LLM
     clean: LLM summary -> library note -> brief entry -> state update
  4. write status.json / status.html, finish with DONE / STOPPED / ERROR

Writes are confined to library/, briefs/, quarantine/, traces/,
status.json and status.html inside the project root.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import signal

from . import arxiv as arxiv_mod
from . import llm as llm_mod
from .config import Config
from .firewall import scan as firewall_scan
from .trace import Status, Tracer

WRITE_DIRS = {"library", "briefs", "quarantine", "traces"}

STOP_FILENAME = "STOP"


class KillSwitch(Exception):
    """Raised when the kill switch fires; the run stops cleanly."""


class Runner:
    def __init__(self, config: Config, backend: str = "mock",
                 demo: bool = False, max_papers: int | None = None):
        self.cfg = config
        self.backend = backend
        self.demo = demo
        self.max_papers = max_papers if max_papers is not None \
            else config.max_papers_per_run
        self.run_id = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.tracer = Tracer(config.project_root, self.run_id)
        self.status = Status(config.project_root, self.run_id)
        self._killed = False
        self.llm_calls = 0
        self._install_signal_handlers()

    # ------------------------------------------------------------ kill ----
    def _install_signal_handlers(self) -> None:
        def handler(signum, frame):
            self._killed = True
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass  # not on the main thread (e.g. under tests)

    def stop_path(self) -> str:
        return self.cfg.path(STOP_FILENAME)

    def check_kill(self, where: str) -> None:
        """Check the kill switch before an action. Traced every time."""
        hit = self._killed or os.path.exists(self.stop_path())
        self.tracer.event("kill_check", where=where,
                          stop_file_exists=os.path.exists(self.stop_path()),
                          signal_received=self._killed, kill=hit)
        if hit:
            raise KillSwitch(f"kill switch fired at {where}")

    # ------------------------------------------------------------ state ---
    def _state_path(self) -> str:
        return self.cfg.path("state.json")

    def load_state(self) -> dict:
        path = self._state_path()
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        return {"seen": {}}

    def save_state(self, state: dict) -> None:
        with open(self._state_path(), "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------ writes --
    def _safe_write(self, rel_dir: str, rel_name: str, content: str) -> str:
        if rel_dir not in WRITE_DIRS:
            raise ValueError(f"write outside allowed dirs refused: {rel_dir}")
        # No path traversal: the name must be a plain filename / dated path.
        if ".." in rel_name or rel_name.startswith("/"):
            raise ValueError(f"unsafe write path refused: {rel_name}")
        full = self.cfg.path(rel_dir, rel_name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
        self.tracer.event("file_write", path=os.path.join(rel_dir, rel_name),
                          bytes=len(content.encode("utf-8")))
        return full

    # ------------------------------------------------------------ fetch ---
    def fetch_papers(self) -> list:
        if self.demo:
            feed_path = self.cfg.path("demo", "feed.xml")
            with open(feed_path, "rb") as fh:
                papers = arxiv_mod.parse_feed(fh.read())
            self.tracer.event("fetch", source="demo/feed.xml",
                              count=len(papers))
            return papers
        papers: list = []
        for topic in self.cfg.topics:
            self.check_kill(f"fetch:{topic['name']}")
            try:
                found = arxiv_mod.fetch_topic(
                    topic["category"], topic["keywords"],
                    self.max_papers, timeout=self.cfg.http_timeout)
            except Exception as exc:  # noqa: BLE001 — traced, run continues
                self.tracer.event("error", where=f"fetch:{topic['name']}",
                                  error=str(exc))
                self.status.update(errors=self.status.data["errors"] + 1,
                                   message=f"fetch failed for {topic['name']}: {exc}")
                continue
            self.tracer.event("fetch", source="arxiv",
                              topic=topic["name"], count=len(found))
            papers.extend(found)
        return papers

    # ------------------------------------------------------------ paper ---
    def quarantine(self, paper: dict, verdict: dict) -> None:
        fname = re.sub(r"[^A-Za-z0-9._-]", "_", paper["id"]) + ".txt"
        content = (
            f"QUARANTINED PAPER — firewall verdict: hostile\n"
            f"arXiv ID: {paper['id']}\nTitle: {paper['title']}\n"
            f"Link: {paper['link']}\n"
            f"Firewall hits: {verdict.get('detail', '')}\n\n"
            f"Abstract (retained for audit only, NEVER sent to an LLM):\n"
            f"{paper['abstract']}\n"
        )
        self._safe_write("quarantine", fname, content)
        self.tracer.event("firewall_verdict", paper_id=paper["id"],
                          verdict="hostile", hits=verdict.get("hits", []),
                          action="quarantined")

    def summarise_paper(self, paper: dict, excerpt: str) -> dict:
        if self.llm_calls >= self.cfg.max_llm_calls_per_run:
            raise RuntimeError(
                f"LLM budget exhausted ({self.cfg.max_llm_calls_per_run} calls/run)")
        self.tracer.event("llm_call", backend=self.backend,
                          paper_id=paper["id"], call_no=self.llm_calls + 1)
        summary = llm_mod.summarise(
            self.backend, paper["title"], paper["abstract"], excerpt,
            project_root=self.cfg.project_root)
        self.llm_calls += 1
        self.status.update(llm_calls=self.llm_calls)
        return summary

    def write_library_note(self, paper: dict, summary: dict,
                           excerpt_source: str) -> str:
        today = datetime.date.today().isoformat()
        notes = "\n".join(f"- {n}" for n in summary.get("notes", [])) or "- (none)"
        md = (
            f"# {paper['title']}\n\n"
            f"- arXiv: [{paper['id']}]({paper['link']})\n"
            f"- Added: {today} (run {self.run_id}, backend `{self.backend}`)\n"
            f"- Text source: {excerpt_source}\n"
            f"- Firewall: clean\n\n"
            f"## Problem\n\n{summary.get('problem', '')}\n\n"
            f"## Method\n\n{summary.get('method', '')}\n\n"
            f"## Key result\n\n{summary.get('key_result', '')}\n\n"
            f"## Why it matters\n\n{summary.get('why_it_matters', '')}\n\n"
            f"## Notes\n\n{notes}\n\n"
            f"## Abstract\n\n{paper['abstract']}\n"
        )
        fname = re.sub(r"[^A-Za-z0-9._-]", "_", paper["id"]) + ".md"
        return self._safe_write("library", os.path.join(today, fname), md)

    def append_brief(self, paper: dict, summary: dict) -> None:
        today = datetime.date.today()
        iso_year, iso_week, _ = today.isocalendar()
        fname = f"{iso_year}-W{iso_week:02d}.md"
        path = self.cfg.path("briefs", fname)
        entry = (
            f"\n## {paper['id']} — {paper['title']}\n\n"
            f"- Link: {paper['link']}\n"
            f"- Problem: {summary.get('problem', '')}\n"
            f"- Key result: {summary.get('key_result', '')}\n"
            f"- Why it matters: {summary.get('why_it_matters', '')}\n"
        )
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                existing = fh.read()
            if paper["id"] in existing:
                # Update the stale entry in place instead of keeping it
                # forever: a re-run after a parser/backend fix must be
                # able to replace empty or outdated sections (28 Nov 2026
                # — the brief kept empty sections for two papers whose
                # library notes had already been regenerated correctly).
                pattern = (r"(?ms)^## " + re.escape(paper["id"]) +
                           r" — .*?(?=^## |\Z)")
                updated, n = re.subn(pattern, entry.strip() + "\n",
                                     existing, count=1)
                if n:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(updated)
                    self.tracer.event("file_write",
                                      path=os.path.join("briefs", fname),
                                      paper_id=paper["id"])
                return
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(entry)
        else:
            header = (f"# Weekly reading brief — {iso_year} week {iso_week}\n\n"
                      f"Generated by Paperwatch (run {self.run_id}). "
                      f"Each entry was firewall-checked before summarising.\n")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(header + entry)
        self.tracer.event("file_write", path=os.path.join("briefs", fname),
                          paper_id=paper["id"])

    def process_paper(self, paper: dict, state: dict) -> str:
        """Returns 'summarised' | 'quarantined' | 'skipped'."""
        self.check_kill(f"paper:{paper['id']}")
        self.status.update(current=f"{paper['id']} — {paper['title'][:60]}")
        excerpt, excerpt_source = "", "abstract only"
        if not self.demo:
            try:
                pdf = arxiv_mod.download_pdf(
                    paper["id"], timeout=self.cfg.http_timeout,
                    max_bytes=self.cfg.max_pdf_mb * 1024 * 1024)
                self.tracer.event("fetch", source="pdf", paper_id=paper["id"],
                                  bytes=len(pdf))
                excerpt = arxiv_mod.extract_text(pdf)
                excerpt_source = ("PDF text (first 3 pages)"
                                  if excerpt else "abstract only (pdftotext unavailable/empty)")
            except Exception as exc:  # noqa: BLE001 — traced, abstract fallback
                self.tracer.event("error", where=f"pdf:{paper['id']}",
                                  error=str(exc))
                self.status.update(errors=self.status.data["errors"] + 1)
        verdict = firewall_scan(
            paper["title"] + "\n" + paper["abstract"] + "\n" + excerpt)
        self.tracer.event("firewall_verdict", paper_id=paper["id"],
                          verdict=verdict["verdict"],
                          hits=verdict.get("hits", []),
                          detail=verdict.get("detail", ""))
        if verdict["verdict"] == "hostile":
            self.quarantine(paper, verdict)
            state["seen"][paper["id"]] = {
                "title": paper["title"], "quarantined": True,
                "run_id": self.run_id}
            self.save_state(state)
            self.status.update(quarantined=self.status.data["quarantined"] + 1)
            return "quarantined"
        summary = self.summarise_paper(paper, excerpt)
        self.write_library_note(paper, summary, excerpt_source)
        self.append_brief(paper, summary)
        state["seen"][paper["id"]] = {
            "title": paper["title"], "quarantined": False,
            "run_id": self.run_id}
        self.save_state(state)
        self.status.update(summarised=self.status.data["summarised"] + 1)
        return "summarised"

    # ------------------------------------------------------------ run -----
    def run(self) -> int:
        """Run one full sweep. Returns a process exit code (0 on DONE or
        on a clean STOPPED kill; 1 on error)."""
        self.tracer.event("run_start", backend=self.backend, demo=self.demo,
                          max_papers=self.max_papers)
        try:
            self.check_kill("run_start")
            papers = self.fetch_papers()
            state = self.load_state()
            new = [p for p in papers if p["id"] not in state.get("seen", {})]
            self.status.update(fetched=len(papers), new=len(new),
                               message=f"{len(new)} new paper(s) of {len(papers)} fetched")
            self.tracer.event("dedupe", fetched=len(papers), new=len(new),
                              seen=len(state.get("seen", {})))
            for paper in new[: self.max_papers]:
                self.check_kill(f"paper:{paper['id']}")
                try:
                    self.process_paper(paper, state)
                except KillSwitch:
                    raise
                except Exception as exc:  # noqa: BLE001 — traced, next paper
                    self.tracer.event("error", where=f"paper:{paper['id']}",
                                      error=str(exc))
                    self.status.update(
                        errors=self.status.data["errors"] + 1,
                        message=f"paper {paper['id']} failed: {exc}")
            self.status.update(state="DONE", current="-",
                               message="sweep complete")
            self.tracer.event("run_end", state="DONE",
                              summarised=self.status.data["summarised"],
                              quarantined=self.status.data["quarantined"])
            return 0
        except KillSwitch as exc:
            self.tracer.event("killed", reason=str(exc))
            self.status.update(state="STOPPED", current="-",
                               message=f"stopped cleanly: {exc}")
            return 0
        except Exception as exc:  # noqa: BLE001 — top-level guard
            self.tracer.event("error", where="run", error=str(exc))
            self.status.update(state="ERROR", message=str(exc))
            return 1
